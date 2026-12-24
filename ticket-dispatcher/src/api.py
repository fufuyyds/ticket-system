"""FastAPI 管理 API（降级版：手动指派台）。

无自动调度——API 是无状态转发 + 号池 CRUD：
  - 号池：通过账号仓库读写（生产可使用 PostgreSQL，文件仅用于兼容/迁移）
  - 指派：POST /workers/{id}/assign 把配好的抢票单组成 Job 推给指定 worker
  - 控制：POST /workers/{id}/stop 终止 worker 当前在飞 Job
  - 状态：GET /workers 读 bus 心跳（含 last_result），实时
拆分部署时由独立服务收集结果、写入日志和协调云资源。生产使用 PostgreSQL，
SQLite 仅保留为开发/回滚兼容后端。WS 推 bus 事件 delta。
"""
from __future__ import annotations
import asyncio
import concurrent.futures
import functools
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import threading
import time
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from .bus import Bus, get_bus, worker_heartbeats
from .service_roles import new_store, split_enabled
from .paths import (
    ACCOUNTS_PATH,
    DASHBOARD_ADMIN_ASSETS,
    DASHBOARD_ADMIN_DIST,
    DASHBOARD_PUBLIC_ASSETS,
    DASHBOARD_PUBLIC_DIST,
    CPP_DASHBOARD_ASSETS,
    PUBLIC_SESSIONS_PATH,
    PUBLIC_TASKS_PATH,
    PUBLIC_TICKET_CATALOG_PATH,
    SETTINGS_PATH,
    ROOT,
)
from .platform.ticket_catalog import (
    build_event_view as _build_event_view,
    ticket_limit_reason as _ticket_limit_reason,
    ticket_max_per_order as _ticket_max_per_order,
    ticket_selectable as _ticket_selectable,
    ticket_status_text as _ticket_status_text,
)
from .account_repository import AccountRepository
from .admin_auth import AdminAuthService, create_auth_router
from .public_auth_binding import grant_binding_cookie_name, request_grant_binding
from .public_state_repository import (
    MAX_PUBLIC_TASKS,
    PublicSessionRepository,
    PublicTaskRepository,
    canonical_account_id as _canonical_account_id,
)
from .rate_limit import PublicRateLimiter
from .read_cache import ReadSnapshotCache
from .request_gate import RequestGate, RequestGateBusy
from .runtime_capacity import RuntimeCapacityPlan
from .store import Store
from .state_backend import postgres_enabled
from .ticket_catalog_repository import TicketCatalogRepository
from .write_coordinator import CoalescingWriter
from .work_lane import BlockingWorkLane, WorkLaneBusy

log = logging.getLogger("api")

WS_EVENT_BATCH_SIZE = 200
WS_EVENT_DELIVERY_LIMIT = 10
WS_EVENT_BACKLOG_LIMIT = 50
WS_EVENT_BUSY_INTERVAL = 0.5
WS_EVENT_IDLE_INTERVAL = 0.5
READ_CACHE_TTL_SECONDS = 1.0
PUBLIC_CATALOG_CACHE_TTL_SECONDS = 10.0
ADMIN_AUDIT_DEFAULT_ROWS = 2000
ADMIN_AUDIT_MAX_ROWS = 2000

_read_cache = ReadSnapshotCache()
_heartbeat_snapshots = ReadSnapshotCache(max_entries=16)
_runtime_capacity = RuntimeCapacityPlan.for_current_host()


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value or default)
    except (TypeError, ValueError):
        return default


def _qr_data_url(text: str, box_size: int = 8) -> str:
    """Return a PNG data URL for QR text so browsers do not depend on third-party image APIs."""
    text = str(text or "").strip()
    if not text:
        return ""
    import base64
    import io
    import qrcode

    qr = qrcode.QRCode(border=2, box_size=max(2, int(box_size or 8)))
    qr.add_data(text)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

# 全局状态（由 lifespan 初始化）
_bus: Optional[Bus] = None
_store: Optional[Store] = None
_collector = None
_worker_config_stamp = None
_worker_configs: dict = {}   # worker_id -> WorkerConfig
_local_agents: dict = {}      # InMemoryBus 本地模式自动拉起的 WorkerAgent
_deleted_workers: set[str] = set()
_cloud_activation_lock = threading.Lock()
_cloud_activation_workers: set[str] = set()
_cloud_release_lock = threading.Lock()
_cloud_release_instances: set[str] = set()
_cloud_release_retry_slots = threading.BoundedSemaphore(4)
_cloud_power_lock = threading.Lock()
_cloud_power_instances: set[str] = set()
_cloud_reconcile_stop = threading.Event()
_cloud_reconcile_thread: threading.Thread | None = None
_account_owner_cache_lock = threading.Lock()
_account_owner_cache_signature: tuple | None = None
_account_owner_cache: dict[str, int] = {}
_account_record_writer = CoalescingWriter(
    lambda records: AccountRepository(ACCOUNTS_PATH).upsert_many(records),
    window_seconds=0.20,
)


def current_store() -> Optional[Store]:
    """供同进程平台扩展读取当前持久化 Store。"""
    return _store


def _write_account_field_batch(
    changes: list[tuple[str, dict]],
) -> list[bool]:
    combined: dict[str, dict] = {}
    canonical_ids: list[str] = []
    for account_id, fields in changes:
        canonical_id = _canonical_account_id(str(account_id or ""))
        canonical_ids.append(canonical_id)
        combined[canonical_id] = {
            **combined.get(canonical_id, {}),
            **fields,
        }
    found = AccountRepository(ACCOUNTS_PATH).update_many_fields(combined)
    return [account_id in found for account_id in canonical_ids]


_account_fields_writer = CoalescingWriter(
    _write_account_field_batch,
    window_seconds=0.20,
)
_public_session_writer = CoalescingWriter(
    lambda sessions: PublicSessionRepository(PUBLIC_SESSIONS_PATH).put_many(sessions),
    window_seconds=0.10,
)
_public_task_create_writer = CoalescingWriter(
    lambda tasks: PublicTaskRepository(PUBLIC_TASKS_PATH).upsert_many(tasks),
    window_seconds=0.10,
)


def _write_operation_batch(records: list[dict]) -> list[bool]:
    if not _store:
        return [False] * len(records)
    record_many = getattr(_store, "record_operations", None)
    if callable(record_many):
        return record_many(records)
    return [
        bool(_store.record_operation(
            record["action"],
            label=record.get("label", ""),
            task_id=record.get("task_id", ""),
            worker_id=record.get("worker_id", ""),
            detail=record.get("detail", ""),
            owner_admin_id=int(record.get("owner_admin_id") or 0),
        ))
        for record in records
    ]


_operation_writer = CoalescingWriter(
    _write_operation_batch,
    window_seconds=0.10,
)

# ── 鉴权 ──


def _positive_env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


# 云厂商 API 是阻塞 I/O。它必须与 FastAPI/AnyIO 的普通同步接口线程池隔离，
# 否则批量创建会占满所有请求线程，让登录、查询和停止操作一起超时。
CLOUD_PROVISION_CONCURRENCY = _runtime_capacity.cloud_provision_workers
_cloud_provision_executor = concurrent.futures.ThreadPoolExecutor(
    max_workers=CLOUD_PROVISION_CONCURRENCY,
    thread_name_prefix="cloud-provision",
)
PUBLIC_UPSTREAM_WORKERS = _runtime_capacity.public_upstream_workers
PUBLIC_STATE_WORKERS = _runtime_capacity.public_state_workers
_public_upstream_lane = BlockingWorkLane(
    "public-upstream",
    max_workers=PUBLIC_UPSTREAM_WORKERS,
    max_inflight=PUBLIC_UPSTREAM_WORKERS * 2,
)
_public_state_lane = BlockingWorkLane(
    "public-state",
    max_workers=PUBLIC_STATE_WORKERS,
    max_inflight=PUBLIC_STATE_WORKERS * 2,
)
_public_profile_executor = concurrent.futures.ThreadPoolExecutor(
    max_workers=2,
    thread_name_prefix="public-profile",
)
_health_executor = concurrent.futures.ThreadPoolExecutor(
    max_workers=2,
    thread_name_prefix="health-probe",
)
_public_bilibili_gate = RequestGate(
    max_concurrency=_runtime_capacity.bilibili_upstream_concurrency,
    acquire_timeout=2.0,
)
_public_bilibili_phone_backfill_lock = threading.Lock()
_public_bilibili_phone_backfills: set[str] = set()


@contextmanager
def _public_bilibili_upstream_slot():
    try:
        with _public_bilibili_gate.slot():
            yield
    except RequestGateBusy as exc:
        raise HTTPException(503, "服务繁忙，请稍后重试") from exc


async def _run_cloud_provisioning(callable_, *args, **kwargs):
    loop = asyncio.get_running_loop()
    call = functools.partial(callable_, *args, **kwargs)
    return await loop.run_in_executor(_cloud_provision_executor, call)


async def _run_bounded_public_work(
    lane: BlockingWorkLane,
    callable_,
    *args,
    **kwargs,
):
    try:
        return await lane.run(callable_, *args, **kwargs)
    except WorkLaneBusy as exc:
        raise HTTPException(503, "服务繁忙，请稍后重试") from exc


async def _run_public_upstream(callable_, *args, **kwargs):
    """隔离并限制公开平台 I/O，避免占满普通请求线程。"""
    return await _run_bounded_public_work(
        _public_upstream_lane,
        callable_,
        *args,
        **kwargs,
    )


async def _run_public_state(callable_, *args, **kwargs):
    """隔离公开会话和申请持久化，避免占满普通请求线程。"""
    return await _run_bounded_public_work(
        _public_state_lane,
        callable_,
        *args,
        **kwargs,
    )


_public_rate_limiter = PublicRateLimiter(
    window_seconds=_positive_env_int(
        "PUBLIC_RATE_LIMIT_WINDOW_SECONDS",
        60,
    ),
    default_limit=_positive_env_int(
        "PUBLIC_RATE_LIMIT_DEFAULT",
        300,
    ),
    route_limits={
        "/public/tasks/query": _positive_env_int(
            "PUBLIC_RATE_LIMIT_QUERY",
            30,
        ),
        "/public/tasks/update": _positive_env_int(
            "PUBLIC_RATE_LIMIT_UPDATE",
            20,
        ),
        "/public/tasks/submit": _positive_env_int(
            "PUBLIC_RATE_LIMIT_SUBMIT",
            20,
        ),
        "/public/authorization/verify": _positive_env_int(
            "PUBLIC_AUTHORIZATION_RATE_LIMIT", 5
        ),
        "/public/bilibili/qr/poll": _positive_env_int(
            "PUBLIC_RATE_LIMIT_QR_POLL",
            60,
        ),
        "/public/bilibili/sms/captcha": _positive_env_int(
            "PUBLIC_RATE_LIMIT_SMS_CAPTCHA",
            10,
        ),
        "/public/bilibili/sms/send": _positive_env_int(
            "PUBLIC_RATE_LIMIT_SMS_SEND",
            5,
        ),
        "/public/bilibili/sms/login": _positive_env_int(
            "PUBLIC_RATE_LIMIT_SMS_LOGIN",
            10,
        ),
        "/cpp/public/authorization/verify": _positive_env_int(
            "PUBLIC_AUTHORIZATION_RATE_LIMIT", 5
        ),
        "/cpp/public/login/password": _positive_env_int(
            "PUBLIC_RATE_LIMIT_SMS_LOGIN", 10
        ),
        "/cpp/public/login/sms/send": _positive_env_int(
            "PUBLIC_RATE_LIMIT_SMS_SEND", 5
        ),
        "/cpp/public/login/sms/verify": _positive_env_int(
            "PUBLIC_RATE_LIMIT_SMS_LOGIN", 10
        ),
        "/cpp/public/tasks/submit": _positive_env_int(
            "PUBLIC_RATE_LIMIT_SUBMIT", 20
        ),
        "/cpp/public/tasks/query": _positive_env_int(
            "PUBLIC_RATE_LIMIT_QUERY", 30
        ),
        "/browser-extension/download": _positive_env_int(
            "BROWSER_EXTENSION_DOWNLOAD_RATE_LIMIT", 10,
        ),
    },
)

_public_sms_phone_limiter = PublicRateLimiter(
    window_seconds=_positive_env_int(
        "PUBLIC_SMS_PHONE_WINDOW_SECONDS",
        600,
    ),
    default_limit=_positive_env_int(
        "PUBLIC_SMS_PHONE_LIMIT",
        5,
    ),
)

_public_sms_login_key_limiter = PublicRateLimiter(
    window_seconds=_positive_env_int(
        "PUBLIC_SMS_LOGIN_KEY_WINDOW_SECONDS",
        10 * 60,
    ),
    default_limit=_positive_env_int(
        "PUBLIC_SMS_LOGIN_KEY_LIMIT",
        5,
    ),
)

_admin_auth_rate_limiter = PublicRateLimiter(
    window_seconds=_positive_env_int("ADMIN_AUTH_RATE_LIMIT_WINDOW_SECONDS", 60),
    default_limit=_positive_env_int("ADMIN_AUTH_RATE_LIMIT_DEFAULT", 120),
    route_limits={
        "/auth/login": _positive_env_int("ADMIN_AUTH_RATE_LIMIT_LOGIN", 10),
        "/auth/geetest/config": _positive_env_int("ADMIN_AUTH_RATE_LIMIT_GEETEST", 30),
        "/auth/register/email-code": _positive_env_int("ADMIN_AUTH_RATE_LIMIT_EMAIL", 5),
        "/auth/register": _positive_env_int("ADMIN_AUTH_RATE_LIMIT_REGISTER", 10),
        "/auth/password-reset/email-code": _positive_env_int(
            "ADMIN_AUTH_RATE_LIMIT_EMAIL",
            5,
        ),
        "/auth/password-reset": _positive_env_int(
            "ADMIN_AUTH_RATE_LIMIT_REGISTER",
            10,
        ),
        "/auth/refresh": _positive_env_int("ADMIN_AUTH_RATE_LIMIT_REFRESH", 120),
    },
)


def _public_client_id(request: Request) -> str:
    direct_ip = request.client.host if request.client else "unknown"
    if direct_ip in {"127.0.0.1", "::1"}:
        real_ip = str(request.headers.get("x-real-ip") or "").strip()
        if real_ip:
            return real_ip
    return direct_ip


def _read_accounts_public(
    admin_user: dict | None = None,
    *,
    include_buyer_details: bool = True,
) -> dict:
    """从当前账号仓库读取并剥掉 cookie。

    cookie 绝不下发前端——只用 has_cookie 标记登录态。
    """
    from .config import load_accounts
    accounts = load_accounts()
    legacy_owner_id = (
        _legacy_owner_id()
        if any(not acc.owner_admin_id for acc in accounts.values())
        else 0
    )
    out = {}
    for aid, acc in accounts.items():
        owner_id = int(acc.owner_admin_id or legacy_owner_id)
        if admin_user and not _can_access_owner(admin_user, owner_id):
            continue
        buyers = [
            {
                "id": b.id,
                "name": b.name,
                **(
                    {"tel": b.tel, "personal_id": b.personal_id}
                    if include_buyer_details
                    else {}
                ),
            }
            for b in acc.buyers
        ]
        out[aid] = {
            "uid": acc.uid,
            "username": acc.username,
            "phone": acc.phone,
            "phone_status": getattr(
                acc,
                "phone_status",
                "available" if acc.phone else "unknown",
            ),
            "program": acc.program,
            "buyers": buyers,
            "status": acc.status,
            "has_cookie": bool(acc.cookie),
            "vip_status": acc.vip_status,
            "vip_type": acc.vip_type,
            "vip_label": acc.vip_label,
            "vip_due_date": acc.vip_due_date,
            "level": int(getattr(acc, "level", 0) or 0),
            "cookie_status": acc.cookie_status,
            "cookie_error": acc.cookie_error,
            "cookie_checked_at": acc.cookie_checked_at,
            "last_login_at": getattr(acc, "last_login_at", 0.0),
            "owner_admin_id": owner_id,
            "activity_project_id": int(getattr(acc, "activity_project_id", 0) or 0),
        }
    if admin_user and _has_multi_owner_scope(admin_user):
        owner_names = _admin_auth.owner_names(
            sorted({item["owner_admin_id"] for item in out.values()})
        )
        for item in out.values():
            item["owner_admin_name"] = owner_names[item["owner_admin_id"]]
    return out


def _update_account_fields(account_id: str, fields: dict) -> bool:
    """把 fields 原子合并进指定账号。返回是否找到该账号。"""
    if not postgres_enabled() and not os.path.exists(ACCOUNTS_PATH):
        return False
    updated = _account_fields_writer.submit((account_id, fields))
    if updated:
        _read_cache.invalidate("accounts_full")
        _read_cache.invalidate("accounts_summary")
    return updated


def _update_account_fields_batch(updates: dict[str, dict]) -> set[str]:
    """在一个仓库事务中更新多个账号。"""
    if not updates or (
        not postgres_enabled() and not os.path.exists(ACCOUNTS_PATH)
    ):
        return set()
    found = AccountRepository(ACCOUNTS_PATH).update_many_fields(updates)
    if found:
        _read_cache.invalidate("accounts_full")
        _read_cache.invalidate("accounts_summary")
    return found


def _save_account_record(record: dict) -> dict:
    saved = _account_record_writer.submit(record)
    _read_cache.invalidate("accounts_full")
    _read_cache.invalidate("accounts_summary")
    return saved


def _fetch_bilibili_buyers(cookie: dict) -> list[dict]:
    import httpx

    headers = {"User-Agent": "Mozilla/5.0", "Cookie": _cookie_text(cookie)}
    with _public_bilibili_upstream_slot():
        with httpx.Client(timeout=10, headers=headers) as client:
            response = client.get(
                "https://show.bilibili.com/api/ticket/buyer/list?nomask=1"
            )
    return [{
        "id": buyer.get("id", 0),
        "name": buyer.get("name", ""),
        "tel": buyer.get("tel", ""),
        "personal_id": buyer.get("personal_id", ""),
        "id_type": buyer.get("id_type", 0),
        "uid": buyer.get("uid", ""),
    } for buyer in response.json().get("data", {}).get("list", [])]


def _refresh_bilibili_buyers_for_account(account_id: str) -> list[dict]:
    from .config import load_account

    acc = load_account(account_id)
    if not acc:
        return []
    sess_data = acc.cookie.get("sess_data", "") or acc.cookie.get("SESSDATA", "")
    if not sess_data:
        return []
    buyers = _fetch_bilibili_buyers(acc.cookie)
    _update_account_fields(account_id, {
        "buyers": buyers,
        "buyers_checked_at": time.time(),
    })
    if _bus:
        _bus.publish({
            "type": "account_refreshed",
            "account_id": account_id,
            "source": "public_buyer_refresh",
        })
    return buyers


def _normalize_cookie_dict(cookie: dict) -> dict:
    return {
        "sess_data": cookie.get("sess_data") or cookie.get("SESSDATA") or "",
        "bili_jct": cookie.get("bili_jct") or cookie.get("csrf") or "",
        "DedeUserID": str(cookie.get("DedeUserID") or cookie.get("dede_user_id") or ""),
    }


def _cookie_export(cookie: dict) -> dict:
    normalized = _normalize_cookie_dict(cookie or {})
    return {
        "SESSDATA": normalized["sess_data"],
        "bili_jct": normalized["bili_jct"],
        "DedeUserID": normalized["DedeUserID"],
    }


def _cookie_text(cookie: dict) -> str:
    return "; ".join(f"{k}={v}" for k, v in _cookie_export(cookie).items() if v)


def _validate_bilibili_cookie(cookie: dict) -> dict:
    import httpx

    normalized = _normalize_cookie_dict(cookie or {})
    if not normalized["sess_data"]:
        return {"logged_in": False, "cookie_status": "missing", "error": "缺少 SESSDATA"}
    headers = {"User-Agent": "Mozilla/5.0", "Cookie": _cookie_text(normalized)}
    try:
        with httpx.Client(timeout=10, headers=headers) as client:
            r = client.get("https://api.bilibili.com/x/web-interface/nav")
            data = r.json().get("data", {})
    except Exception as exc:  # noqa: BLE001
        return {"logged_in": False, "cookie_status": "invalid", "error": f"登录态校验失败: {exc}"}
    if data.get("isLogin"):
        level_info = data.get("level_info") or {}
        return {
            "logged_in": True,
            "cookie_status": "valid",
            "uid": int(data.get("mid") or normalized.get("DedeUserID") or 0),
            "username": data.get("uname", ""),
            "vip_status": data.get("vipStatus", 0),
            "vip_type": data.get("vipType", 0),
            "vip_label": str((data.get("vip_label") or {}).get("text") or "").strip(),
            "vip_due_date": data.get("vipDueDate", 0),
            "level": level_info.get("current_level", 0),
            "level_info": level_info,
        }
    return {"logged_in": False, "cookie_status": "invalid", "error": "账号 cookie 已失效，请重新登录"}


def _public_task_snapshot() -> list[dict]:
    return PublicTaskRepository(PUBLIC_TASKS_PATH).snapshot()


def _upsert_public_task(record: dict) -> None:
    saved = _public_task_create_writer.submit(record)
    archive = getattr(_store, "record_application", None) if _store else None
    if callable(archive):
        archive(saved)


def _save_public_session(session: dict) -> dict:
    return _public_session_writer.submit(session)


def _account_cookie_header(account_id: str, required: bool = False) -> str:
    from .config import load_account

    account_id = _canonical_account_id(str(account_id or ""))
    acc = load_account(account_id)
    if not acc:
        if required:
            raise HTTPException(401, "账号登录态不存在，请重新登录")
        return ""
    cookie_header = _cookie_text(acc.cookie or {})
    if required and not cookie_header:
        raise HTTPException(401, "账号 Cookie 不完整，请重新登录")
    return cookie_header


def _public_cookie_header(body: dict | None = None, account_id: str = "") -> str:
    body = body or {}
    if account_id:
        return _account_cookie_header(account_id, required=True)
    token = str(body.get("token") or "").strip()
    if not token:
        return ""
    sess = _public_session(token)
    return _account_cookie_header(sess["account_id"], required=True)


def _public_event_cookie_header(body: dict | None = None) -> str:
    """Resolve event-query auth without exposing a task account's cookie."""
    body = body or {}
    cookie_header = _public_cookie_header(body)
    if cookie_header:
        return cookie_header

    task_id = str(body.get("lookup_task_id") or "").strip()
    phone = str(body.get("lookup_phone") or "").strip()
    if not task_id and not phone:
        return ""
    if not task_id or not phone:
        raise HTTPException(400, "查询任务身份参数不完整")
    if not (phone.isdigit() and len(phone) == 11):
        raise HTTPException(400, "请输入 11 位完整手机号")

    target = next(
        (
            task
            for task in _public_task_snapshot()
            if str(task.get("task_id") or "") == task_id
        ),
        None,
    )
    if not target:
        raise HTTPException(404, "抢票配置不存在")
    if not _public_task_matches_phone(target, phone):
        raise HTTPException(403, "手机号与抢票配置不匹配")
    return _account_cookie_header(
        str(target.get("account_id") or ""),
        required=True,
    )


def _public_project_raw(project_id: int | str, sale_date: str = "", cookie_header: str = "") -> dict:
    import httpx

    def load() -> dict:
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Referer": f"https://show.bilibili.com/platform/detail.html?id={project_id}",
        }
        if cookie_header:
            headers["Cookie"] = cookie_header
        with httpx.Client(timeout=10, headers=headers) as client:
            r = client.get(
                "https://show.bilibili.com/api/ticket/project/getV2",
                params={"version": 134, "id": project_id},
            )
            data = r.json()
            code = data.get("code", data.get("errno", -1))
            if code != 0:
                return data
            info = data.get("data") or {}
            selected_sale_date = str(sale_date or "").strip()
            if not selected_sale_date and info.get("project_type", 1) == 2:
                sales_dates = info.get("sales_dates") or []
                first = sales_dates[0] if sales_dates else {}
                selected_sale_date = str((first.get("date") if isinstance(first, dict) else first) or "").strip()
            if selected_sale_date and info.get("project_type", 1) == 2:
                by_date = client.get(
                    "https://show.bilibili.com/api/ticket/project/infoByDate",
                    params={"id": project_id, "date": selected_sale_date},
                ).json()
                if by_date.get("code") == 0:
                    info = {**info, **(by_date.get("data") or {})}
                    info["_selected_sale_date"] = selected_sale_date
                    data["data"] = info
                else:
                    return by_date
        return data

    try:
        return _public_bilibili_gate.get(
            (str(project_id), str(sale_date or "")),
            load,
            ttl=3.0,
            stale_ttl=30.0,
        )
    except RequestGateBusy as exc:
        raise HTTPException(503, "服务繁忙，请稍后重试") from exc


def _find_public_ticket_option(
    project_id: int,
    screen_id: int,
    sku_id: int,
    sale_date: str = "",
    cookie_header: str = "",
) -> tuple[dict, dict, dict]:
    data = _public_project_raw(project_id, sale_date=sale_date, cookie_header=cookie_header)
    code = data.get("code", data.get("errno", -1))
    if code != 0:
        raise HTTPException(400, data.get("message") or data.get("msg") or "活动查询失败")
    info = data.get("data") or {}
    for screen in info.get("screen_list", []) or []:
        if _safe_int(screen.get("id")) != screen_id:
            continue
        for sku in screen.get("ticket_list", []) or []:
            if _safe_int(sku.get("id")) == sku_id:
                return info, screen, sku
    raise HTTPException(400, "所选场次或票档不存在，请重新查询活动")


def _validate_public_ticket_payload(
    body: dict,
    project_id: int,
    screen_id: int,
    sku_id: int,
    account_id: str = "",
) -> dict:
    cookie_header = _public_cookie_header(body, account_id=account_id)
    info, screen, sku = _find_public_ticket_option(
        project_id,
        screen_id,
        sku_id,
        str(body.get("sale_date") or ""),
        cookie_header=cookie_header,
    )
    if not _ticket_selectable(screen):
        reason = _ticket_limit_reason(screen) or f"当前{_ticket_status_text(screen)}"
        raise HTTPException(400, f"该场次{reason}，不能提交抢票")
    if not _ticket_selectable(sku):
        reason = _ticket_limit_reason(sku) or f"当前{_ticket_status_text(sku)}"
        raise HTTPException(400, f"该票档{reason}，不能提交抢票")
    contact_name = str(body.get("contact_name") or "").strip()
    contact_tel = str(body.get("contact_tel") or "").strip()
    has_contact_count = bool(
        contact_name
        and contact_tel
        and _safe_int(body.get("count"), 0) > 0
        and not (body.get("buyer_ids") or [])
    )
    id_bind_raw = body["id_bind"] if "id_bind" in body else info.get("id_bind", 1)
    id_bind = 0 if has_contact_count else int(1 if id_bind_raw is None else id_bind_raw)
    if id_bind == 0:
        requested_count = int(body.get("count") or 1)
    else:
        requested_count = len(body.get("buyer_ids") or [])
    if requested_count <= 0:
        raise HTTPException(400, "请选择购买人或填写购票数量")
    max_count = _ticket_max_per_order(sku)
    if requested_count > max_count:
        unit = "张" if id_bind == 0 else "位购买人"
        raise HTTPException(400, f"该票档限购 {max_count} 张，不能选择 {requested_count} {unit}")
    price = int(sku.get("price") or 0)
    return {
        "project_name": info.get("name", ""),
        "venue_text": " · ".join([x for x in (info.get("city_name", ""), info.get("venue_name", "")) if x]),
        "id_bind": id_bind,
        "screen_name": screen.get("name", ""),
        "sku_desc": sku.get("desc", ""),
        "sale_start": sku.get("sale_start") or screen.get("sale_start", ""),
        "price": price,
        "pay_money": price * requested_count,
        "unit_price": price,
        "count": requested_count,
        "max_per_order": max_count,
        "sale_date": info.get("_selected_sale_date") or body.get("sale_date") or "",
        "ticket_status": _ticket_status_text(sku),
        "hot_project": bool(info.get("hotProject", False)),
        "buyer_info": str(info.get("buyer_info") or ""),
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _bus, _store, _collector, _worker_configs, _local_agents
    from anyio import to_thread

    to_thread.current_default_thread_limiter().total_tokens = _runtime_capacity.api_threads
    log.info("运行容量计划: %s", _runtime_capacity.as_dict())
    _bus = get_bus()
    split = split_enabled()
    if split and not getattr(_bus, "supports_durable_events", False):
        raise RuntimeError("拆分部署需要共享 Redis")
    _store = new_store()
    archived_applications = _store.record_applications(_public_task_snapshot())
    if archived_applications:
        log.info("已同步 %d 条抢票申请到审计库", sum(archived_applications))

    from .config import load_accounts
    task_owners = {
        str(task.get("job_id") or ""): int(task.get("owner_admin_id") or _legacy_owner_id())
        for task in _public_task_snapshot()
        if task.get("job_id")
    }
    account_owners = {
        account_id: int(account.owner_admin_id or _legacy_owner_id())
        for account_id, account in load_accounts().items()
    }
    backfilled = _store.backfill_attempt_owners(
        task_owners, account_owners, _legacy_owner_id()
    )
    if backfilled:
        log.info("已补齐 %d 条历史实例的管理员归属", backfilled)

    from .config import load_settings, load_workers
    settings = load_settings()
    _worker_configs = {w.worker_id: w for w in load_workers(settings)}

    # Repair terminal cloud state before Collector can consume a delayed Redis
    # result from an earlier process and make released tasks visible again.
    _normalize_released_public_tasks()

    _collector = None
    if not split:
        from .collector import Collector
        from .notify import Notifier
        _collector = Collector(
            bus=_bus,
            store=_store,
            notifier=Notifier(config_resolver=_push_config_for_owner),
        )
        collector_thread = threading.Thread(
            target=_collector.start,
            daemon=True,
            name="collector",
        )
        collector_thread.start()

    # InMemoryBus（单进程模式）下为每个配置的 worker 起一个 WorkerAgent，否则派发的 Job 无人消费
    from .bus import InMemoryBus
    if isinstance(_bus, InMemoryBus):
        for w in _worker_configs.values():
            _start_local_worker(w)

    if not split:
        _resume_pending_cloud_operations()
        _start_cloud_activation_reconciler()
    else:
        log.info("网站独立运行，结果、日志、云资源协调由独立服务负责")
    if not split:
        from .cloud import prewarm_local_source_archives
        prewarm_local_source_archives()

    yield

    if not split:
        _stop_cloud_activation_reconciler()
    if _collector:
        _collector.stop()
        collector_thread.join(timeout=5)
        if collector_thread.is_alive():
            log.warning("Collector 在关闭等待时间内未退出")
    for agent in list(_local_agents.values()):
        agent.stop()
    _local_agents.clear()
    _store.close()
    _bus.close()
    if postgres_enabled():
        from .postgres_state_repository import close_state_pool

        close_state_pool()


_expose_api_docs = os.environ.get("ADMIN_EXPOSE_API_DOCS", "") == "1"
app = FastAPI(
    title="ticket-dispatcher",
    lifespan=lifespan,
    docs_url="/docs" if _expose_api_docs else None,
    redoc_url="/redoc" if _expose_api_docs else None,
    openapi_url="/openapi.json" if _expose_api_docs else None,
)
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)
_admin_auth = AdminAuthService(
    access_ttl=_positive_env_int("ADMIN_ACCESS_TOKEN_TTL_SECONDS", 600),
    refresh_ttl=_positive_env_int(
        "ADMIN_REFRESH_TOKEN_TTL_SECONDS",
        30 * 24 * 60 * 60,
    ),
)
app.include_router(create_auth_router(_admin_auth))
_dashboard_routes_installed = False


def _health_probe() -> None:
    """用独立探针线程检查鉴权和高频状态数据库。"""
    with _admin_auth._connect() as db:
        db.execute("SELECT 1").fetchone()
    if postgres_enabled():
        from .postgres_state_repository import probe_runtime_state

        probe_runtime_state()


@app.get("/livez", include_in_schema=False)
async def livez():
    """只证明事件循环仍能响应；watchdog 不因数据库暂时变慢而重启 API。"""
    return {"status": "ok"}


@app.get("/readyz", include_in_schema=False)
async def readyz():
    """证明 API 依赖的鉴权与运行状态数据库可用。"""
    try:
        loop = asyncio.get_running_loop()
        await asyncio.wait_for(
            loop.run_in_executor(_health_executor, _health_probe),
            timeout=2.0,
        )
    except TimeoutError:
        return JSONResponse(
            status_code=503,
            content={"status": "unhealthy", "reason": "probe_timeout"},
        )
    except Exception:
        log.exception("健康探针访问鉴权数据库失败")
        return JSONResponse(
            status_code=503,
            content={"status": "unhealthy", "reason": "database_unavailable"},
        )
    return {"status": "ok"}


@app.get("/healthz", include_in_schema=False)
async def healthz():
    """兼容已有部署探针；新 watchdog 使用 /livez。"""
    return await readyz()


def _legacy_owner_id() -> int:
    """未标记归属的旧数据统一视为超级管理员数据。"""
    try:
        return _admin_auth.default_owner_id()
    except HTTPException:
        return 0


def _push_config_for_owner(owner_admin_id: int | str | None) -> dict:
    """按任务归属读取推送；历史任务和旧全局配置归超级管理员。"""
    owner_id = int(owner_admin_id or _legacy_owner_id())
    configured = _admin_auth.load_push_config(owner_id)
    if configured is not None:
        return configured
    if owner_id == _legacy_owner_id():
        from .config import load_bhyg_settings
        legacy = load_bhyg_settings().get("push_config") or {"push_actions": []}
        try:
            return _admin_auth.normalize_push_config(legacy)
        except HTTPException:
            log.warning("旧 BHYG 推送配置无法迁移，已按空配置处理")
    return {"push_actions": []}


def _request_admin(request: Request | None) -> dict:
    if request is None:
        # 供模块内部复用核心函数；HTTP 路由始终由 FastAPI 注入 Request。
        return {"id": _legacy_owner_id(), "username": "system", "role": "super_admin"}
    user = getattr(request.state, "admin_user", None)
    if not user:
        raise HTTPException(401, "请先登录管理端")
    return user


def _visible_owner_ids_for(user: dict) -> set[int] | None:
    """返回当前请求已经解析好的可见范围。

    中间件签发的真实用户都会携带 visible_owner_ids。少量内部调用和旧测试桩
    只有 id/role，此时应保守退化为“仅本人”，不能反查全局鉴权库扩大范围。
    """
    if user.get("role") == "super_admin":
        return None
    if "visible_owner_ids" not in user:
        return {int(user["id"])}
    return {int(owner_id) for owner_id in (user.get("visible_owner_ids") or ())}


def _can_access_owner(user: dict, owner_admin_id: int | str | None) -> bool:
    if user.get("role") == "super_admin":
        return True
    visible_ids = _visible_owner_ids_for(user)
    return int(owner_admin_id or _legacy_owner_id()) in {
        int(owner_id) for owner_id in (visible_ids or ())
    }


def _owner_query_filter(user: dict) -> int | None:
    """单归属身份可下推 SQL；一级代理需取宽结果后再按团队范围过滤。"""
    if user.get("role") == "super_admin":
        return None
    visible_ids = _visible_owner_ids_for(user)
    normalized = {int(owner_id) for owner_id in (visible_ids or ())}
    return next(iter(normalized)) if len(normalized) == 1 else None


def _has_multi_owner_scope(user: dict) -> bool:
    if user.get("role") == "super_admin":
        return True
    visible_ids = _visible_owner_ids_for(user)
    return len(visible_ids or ()) > 1


def _read_scope_key(user: dict) -> tuple:
    """缓存隔离键：真实身份、有效角色、视角及可见归属均参与分区。"""
    visible_ids = _visible_owner_ids_for(user)
    return (
        int(user.get("id") or 0),
        str(user.get("role") or ""),
        str(user.get("actual_role") or ""),
        str(user.get("perspective") or ""),
        None if visible_ids is None else tuple(sorted(int(value) for value in visible_ids)),
    )


def _cached_read(namespace: str, user: dict, loader, *, ttl: float = READ_CACHE_TTL_SECONDS):
    return _read_cache.get((namespace, _read_scope_key(user)), loader, ttl=ttl)


def _can_manage_owner(user: dict, owner_admin_id: int | str | None) -> bool:
    """团队上级获得只读可见权；业务写操作仍只允许本人或超级管理员。"""
    if user.get("role") == "super_admin":
        return True
    return int(owner_admin_id or _legacy_owner_id()) == int(user["id"])


def _require_owner_access(request: Request | None, owner_admin_id: int | str | None) -> dict:
    user = _request_admin(request)
    if not _can_manage_owner(user, owner_admin_id):
        # 不向无写权限的代理泄露资源是否存在。
        raise HTTPException(404, "资源不存在")
    return user


def _account_owner_id(account_id: str) -> int:
    from .config import load_account, load_accounts

    if postgres_enabled():
        account = load_account(_canonical_account_id(str(account_id or "")))
        if not account:
            raise HTTPException(404, "账号不存在")
        return int(account.owner_admin_id or _legacy_owner_id())

    global _account_owner_cache_signature, _account_owner_cache
    try:
        stat = os.stat(ACCOUNTS_PATH)
        file_signature = (stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size)
    except FileNotFoundError:
        file_signature = None
    # loader id 让测试替身和热替换不会误用生产文件的缓存。
    signature = (id(load_accounts), file_signature)
    with _account_owner_cache_lock:
        if signature != _account_owner_cache_signature:
            accounts = load_accounts()
            _account_owner_cache = {
                _canonical_account_id(str(key or "")): int(account.owner_admin_id or 0)
                for key, account in accounts.items()
            }
            _account_owner_cache_signature = signature
        owner_id = _account_owner_cache.get(_canonical_account_id(str(account_id or "")))
    if owner_id is None:
        raise HTTPException(404, "账号不存在")
    return int(owner_id or _legacy_owner_id())


def require_account_access(request: Request, account_id: str) -> dict:
    """平台扩展路由也通过该函数执行账号级权限检查。"""
    return _require_owner_access(request, _account_owner_id(account_id))


def require_account_read_access(request: Request, account_id: str) -> dict:
    """允许一级代理只读查看直属二级代理账号的平台核对数据。"""
    user = _request_admin(request)
    if not _can_access_owner(user, _account_owner_id(account_id)):
        raise HTTPException(404, "账号不存在")
    return user


def _task_owner_id(task: dict) -> int:
    return int(task.get("owner_admin_id") or _legacy_owner_id())


def _require_task_access(request: Request | None, task: dict) -> dict:
    return _require_owner_access(request, _task_owner_id(task))


def _visible_task(task: dict, user: dict) -> bool:
    return _can_access_owner(user, _task_owner_id(task))


def _decorate_owners(items: list[dict], user: dict) -> list[dict]:
    """批量补充归属信息，避免任务卡片数量放大 SQLite 连接数。"""
    results = []
    for item in items:
        result = dict(item)
        result["owner_admin_id"] = _task_owner_id(result)
        results.append(result)
    if _has_multi_owner_scope(user):
        owner_names = _admin_auth.owner_names(
            sorted({result["owner_admin_id"] for result in results})
        )
        for result in results:
            result["owner_admin_name"] = owner_names[result["owner_admin_id"]]
    else:
        current_owner_id = int(user.get("id") or 0)
        current_owner_name = str(user.get("username") or "").strip()
        for result in results:
            if result["owner_admin_id"] == current_owner_id and current_owner_name:
                result["owner_admin_name"] = current_owner_name
    return results


def _visible_scope(user: dict) -> tuple[set[str], set[str], set[str]]:
    if postgres_enabled():
        tasks = PublicTaskRepository(PUBLIC_TASKS_PATH).list_tasks(
            owner_ids=_visible_owner_ids_for(user),
        )
    else:
        tasks = [task for task in _public_task_snapshot() if _visible_task(task, user)]
    return (
        {str(task.get("task_id") or "") for task in tasks},
        {str(task.get("job_id") or "") for task in tasks},
        {str(task.get("worker_id") or "") for task in tasks},
    )


def _event_visibility_scope(
    user: dict,
) -> tuple[set[str], set[str], set[str], set[str]]:
    """一次构建事件权限范围，避免每条 WS 事件重复解析任务与账号文件。"""
    task_ids, job_ids, worker_ids = _visible_scope(user)
    account_ids = set(_read_accounts_public(user))
    return task_ids, job_ids, worker_ids, account_ids


def _history_owner_id(item: dict) -> int:
    """历史记录的权限以持久化归属为准，不能依赖仍存活的实例快照。"""
    return int(item.get("owner_admin_id") or _legacy_owner_id())


def _scope_history_rows(rows: list[dict], user: dict) -> list[dict]:
    visible = []
    for row in rows:
        owner_id = _history_owner_id(row)
        if not _can_access_owner(user, owner_id):
            continue
        item = dict(row)
        item["owner_admin_id"] = owner_id
        visible.append(item)
    if _has_multi_owner_scope(user):
        owner_names = _admin_auth.owner_names(
            sorted({item["owner_admin_id"] for item in visible})
        )
        for item in visible:
            item["owner_admin_name"] = owner_names[item["owner_admin_id"]]
    else:
        current_owner_id = int(user.get("id") or 0)
        current_owner_name = str(user.get("username") or "").strip()
        for item in visible:
            if item["owner_admin_id"] == current_owner_id and current_owner_name:
                item["owner_admin_name"] = current_owner_name
    return visible


def _visible_event(
    event: dict,
    user: dict,
    scope: tuple[set[str], set[str], set[str], set[str]] | None = None,
) -> bool:
    if user.get("role") == "super_admin":
        return True
    owner_id = event.get("owner_admin_id")
    if owner_id:
        return _can_access_owner(user, owner_id)
    task_ids, job_ids, worker_ids, account_ids = (
        scope if scope is not None else _event_visibility_scope(user)
    )
    return bool(
        str(event.get("task_id") or "") in task_ids
        or str(event.get("job_id") or "") in job_ids
        or str(event.get("worker_id") or "") in worker_ids
        or str(event.get("account_id") or "") in account_ids
    )


_PUBLIC_AUTH_BINDING_COOKIE = "td_public_auth_binding"


def _public_authorization(
    body: dict | None,
    request: Request | None = None,
) -> dict:
    token = str((body or {}).get("authorization_token") or "").strip()
    if not token:
        raise HTTPException(401, "请先输入并验证授权码")
    binding = ""
    if request is not None:
        binding = request_grant_binding(request.cookies, _PUBLIC_AUTH_BINDING_COOKIE, token)
        if not binding:
            raise HTTPException(401, "授权已失效，请重新输入授权码")
    return _admin_auth.verify_client_grant(token, binding=binding)


def _install_dashboard_routes(application: FastAPI) -> None:
    """挂载构建后的 Vue 前端，让 API 节点也能直接打开网页。"""
    global _dashboard_routes_installed
    if _dashboard_routes_installed:
        return
    _dashboard_routes_installed = True

    if os.path.isdir(DASHBOARD_ADMIN_ASSETS):
        application.mount(
            "/admin-assets",
            StaticFiles(directory=DASHBOARD_ADMIN_ASSETS),
            name="dashboard-admin-assets",
        )
    if os.path.isdir(DASHBOARD_PUBLIC_ASSETS):
        application.mount(
            "/public-assets",
            StaticFiles(directory=DASHBOARD_PUBLIC_ASSETS),
            name="dashboard-public-assets",
        )
    if os.path.isdir(CPP_DASHBOARD_ASSETS):
        application.mount(
            "/cpp/assets",
            StaticFiles(directory=CPP_DASHBOARD_ASSETS),
            name="dashboard-cpp-assets",
        )
    def _frontend_file(full_path: str = ""):
        if not os.path.isdir(DASHBOARD_ADMIN_DIST):
            raise HTTPException(404, "前端未构建，请先运行：cd dashboard && npm install && npm run build")

        dist_root = os.path.abspath(DASHBOARD_ADMIN_DIST)
        requested = os.path.abspath(os.path.join(dist_root, full_path))
        if os.path.commonpath([dist_root, requested]) == dist_root and os.path.isfile(requested):
            return FileResponse(requested)

        # 仅已知网页路由回退到 Vue，已删除或拼错的 API 地址应返回未找到。
        navigation_path = "/" + full_path.strip("/")
        if navigation_path == "/ticket-fufu":
            navigation_path = "/"
        elif navigation_path.startswith("/ticket-fufu/"):
            navigation_path = navigation_path.removeprefix("/ticket-fufu")
        if navigation_path not in _ADMIN_DASHBOARD_PATHS:
            raise HTTPException(404, "页面不存在")

        index_path = os.path.join(DASHBOARD_ADMIN_DIST, "index.html")
        if os.path.isfile(index_path):
            return FileResponse(index_path, headers={"Cache-Control": "no-store"})
        raise HTTPException(404, "前端入口文件不存在，请重新构建 dashboard")

    application.add_api_route("/", _frontend_file, methods=["GET"], include_in_schema=False)
    application.add_api_route("/{full_path:path}", _frontend_file, methods=["GET"], include_in_schema=False)


def _dashboard_index_response() -> FileResponse:
    index_path = os.path.join(DASHBOARD_ADMIN_DIST, "index.html")
    if os.path.isfile(index_path):
        return FileResponse(index_path, headers={"Cache-Control": "no-store"})
    raise HTTPException(404, "前端入口文件不存在，请重新构建 dashboard")


def _public_index_response() -> FileResponse:
    index_path = os.path.join(DASHBOARD_PUBLIC_DIST, "public.html")
    if os.path.isfile(index_path):
        return FileResponse(
            index_path,
            headers={"Cache-Control": "no-store"},
        )
    raise HTTPException(404, "公开用户端入口文件不存在，请重新构建 dashboard")

# ── 平台 API 扩展点 ──
# Driver 作者可以通过 register_api_router() 注册平台特定的端点（如扫码登录、活动查询等）。
# 注册的路由会在 lifespan 启动时自动挂载到 app 上。
# 用法：
#   from src.api import register_api_router
#   from fastapi import APIRouter
#   router = APIRouter(prefix="/bilibili", tags=["bilibili"])
#   @router.post("/qr/gen")
#   async def qr_gen(): ...
#   register_api_router(router)
_pending_routers: list = []


def register_api_router(router) -> None:
    """注册平台特定的 API 路由。在 Driver 模块初始化时调用，路由会在 app 启动时自动挂载。"""
    _pending_routers.append(router)


# 在 lifespan 中挂载已注册的路由
_original_lifespan = lifespan


@asynccontextmanager
async def _lifespan_with_routers(application: FastAPI):
    mounted = getattr(application.state, "platform_routers", [])
    for r in _pending_routers:
        if r not in mounted:
            # include_router 会合并 lifespan，但此时应用已进入启动流程；由下方显式管理。
            previous_context = application.router.lifespan_context
            application.include_router(r)
            application.router.lifespan_context = previous_context
            mounted.append(r)
            log.info("已挂载扩展路由: prefix=%s", getattr(r, 'prefix', '?'))
    application.state.platform_routers = mounted
    _install_dashboard_routes(application)
    async with AsyncExitStack() as stack:
        ctx = await stack.enter_async_context(_original_lifespan(application))
        for r in mounted:
            await stack.enter_async_context(r.lifespan_context(application))
        yield ctx


# 替换 lifespan
app.router.lifespan_context = _lifespan_with_routers

# 管理端与 API 默认同源；确需跨域时显式配置白名单，禁止凭证配合通配来源。
_cors_origins = [
    value.strip()
    for value in os.environ.get("ADMIN_CORS_ORIGINS", "").split(",")
    if value.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)

def _admin_api_path(path: str) -> bool:
    if path == "/bilibili/login.html":
        return False
    prefixes = (
        "/workers",
        "/accounts",
        "/drivers",
        "/status",
        "/metrics",
        "/history",
        "/events",
        "/admin",
        "/bilibili",
        "/xianyu",
        "/cpp/admin",
    )
    return any(path == prefix or path.startswith(f"{prefix}/") for prefix in prefixes)


_ADMIN_DASHBOARD_PATHS = frozenset({
    "/",
    "/login",
    "/register",
    "/forgot-password",
    "/instances",
    "/settings",
    "/accounts",
    "/audit",
    "/revenue",
    "/management",
    "/users",
})


def _admin_dashboard_navigation(request: Request) -> bool:
    """识别浏览器页面导航，避免 Vue History 路由被同名 API 抢占。"""
    return bool(
        request.method == "GET"
        and request.url.path in _ADMIN_DASHBOARD_PATHS
        and "text/html" in request.headers.get("accept", "").lower()
    )


# 公开接口限流 + 管理端 Access Token 校验
@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    path = request.url.path
    client_id = _public_client_id(request)
    if _admin_dashboard_navigation(request):
        return _dashboard_index_response()
    if path.startswith("/public/") or path.startswith("/cpp/public/") or path == "/browser-extension/download":
        decision = _public_rate_limiter.check(
            path,
            client_id,
        )
        if not decision.allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "请求过于频繁，请稍后重试"},
                headers={"Retry-After": str(decision.retry_after)},
            )
    elif path.startswith("/auth/"):
        decision = _admin_auth_rate_limiter.check(path, client_id)
        if not decision.allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "操作过于频繁，请稍后重试"},
                headers={"Retry-After": str(decision.retry_after)},
            )
    elif request.method != "OPTIONS" and _admin_api_path(path):
        authorization = request.headers.get("authorization", "")
        if not authorization.startswith("Bearer "):
            return JSONResponse(
                status_code=401,
                content={"detail": "请先登录管理端"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            request.state.admin_user = _admin_auth.apply_perspective(
                _admin_auth.verify_access(authorization[7:].strip()),
                request.headers.get("x-admin-perspective"),
            )
        except HTTPException as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail},
                headers={"WWW-Authenticate": "Bearer"},
            )
    return await call_next(request)


# ═══════════════════════════════════════════
#  公开用户入口 API
# ═══════════════════════════════════════════


@app.post("/public/authorization/verify")
def public_verify_authorization(
    body: dict,
    request: Request,
    response: Response,
):
    """授权码验证成功后签发短时登录许可。"""
    binding = secrets.token_urlsafe(32)
    grant = _admin_auth.issue_client_grant(
        str(body.get("code") or ""),
        client_id=_public_client_id(request),
        binding=binding,
    )
    forwarded_proto = str(request.headers.get("x-forwarded-proto") or "").lower()
    response.set_cookie(
        grant_binding_cookie_name(_PUBLIC_AUTH_BINDING_COOKIE, grant["authorization_token"]),
        binding,
        max_age=int(grant["expires_in"]),
        httponly=True,
        secure=request.url.scheme == "https" or forwarded_proto == "https",
        samesite="strict",
        path="/public/",
    )
    response.headers["Cache-Control"] = "no-store"
    return grant


@app.get("/bilibili/login.html", include_in_schema=False)
def public_bilibili_page():
    return _public_index_response()


def _ticket_catalog_item_body(body: dict) -> tuple[int, str]:
    project_id = _safe_int(body.get("project_id"), 0)
    display_name = str(body.get("display_name") or "").strip()
    if project_id <= 0:
        raise HTTPException(400, "请输入有效的票务项目 ID")
    if not display_name:
        raise HTTPException(400, "请输入用户端显示名称")
    if len(display_name) > 80:
        raise HTTPException(400, "用户端显示名称不能超过 80 个字符")
    return project_id, display_name


def _ticket_catalog_public_view(item: dict) -> dict:
    return {
        "project_id": int(item.get("project_id") or 0),
        "display_name": str(item.get("display_name") or ""),
    }


@app.get("/public/ticket-catalog")
def public_ticket_catalog():
    """返回超级管理员发布的可选票务，不暴露管理审计字段。"""
    def load():
        records = TicketCatalogRepository(PUBLIC_TICKET_CATALOG_PATH).snapshot()
        return {
            "tickets": [
                _ticket_catalog_public_view(item)
                for item in records
                if _safe_int(item.get("project_id"), 0) > 0
                and str(item.get("display_name") or "").strip()
            ],
        }

    return _read_cache.get(
        ("ticket_catalog", "public"),
        load,
        ttl=PUBLIC_CATALOG_CACHE_TTL_SECONDS,
    )


def public_event_info(body: dict):
    """公开活动查询。入参 {project_id, token?}。"""
    project_id = body.get("project_id")
    if not project_id:
        raise HTTPException(400, "缺少 project_id")
    data = _public_project_raw(
        project_id,
        str(body.get("sale_date") or ""),
        cookie_header=_public_event_cookie_header(body),
    )
    code = data.get("code", data.get("errno", -1))
    if code != 0:
        return {"error": data.get("message") or data.get("msg", "查询失败"), "errno": code}
    info = data.get("data", {})
    return _build_event_view(
        project_id,
        info,
        sale_date=str(info.get("_selected_sale_date") or ""),
    )


@app.get("/public/cloud/bootstrap/{token}.sh", response_class=PlainTextResponse)
def public_cloud_bootstrap(
    token: str,
    request: Request,
    program: str = "bhyg",
    worker_id: str = "",
    parallel: int = 1,
):
    """Cloud-init entrypoint for ECS workers.

    The URL is token-protected while still living under /public so fresh ECS
    instances can fetch it through the existing Nginx public route.
    """
    from .cloud import local_bootstrap_script, require_package_token

    try:
        require_package_token(token)
    except PermissionError:
        raise HTTPException(404, "not found") from None
    base_url = str(request.base_url).rstrip("/")
    try:
        script = local_bootstrap_script(
            token,
            base_url,
            program,
            worker_id,
            parallel_parts=max(1, min(parallel, 16)),
        )
    except ValueError:
        raise HTTPException(400, "不支持的抢票工具") from None
    return PlainTextResponse(script, media_type="text/x-shellscript")


@app.get("/public/cloud/report/{token}")
def public_cloud_report(
    token: str,
    program: str = "bhyg",
    worker_id: str = "",
    stage: str = "",
):
    from .cloud import require_package_token

    try:
        require_package_token(token)
    except PermissionError:
        raise HTTPException(404, "not found") from None
    safe_program = str(program or "")[:32]
    safe_worker = str(worker_id or "")[:128]
    safe_stage = str(stage or "")[:128]
    log.info(
        "云 worker 初始化阶段: program=%s worker=%s stage=%s",
        safe_program,
        safe_worker,
        safe_stage,
    )
    return {"status": "ok"}


@app.get("/public/cloud/package/{token}.tar.gz")
@app.get("/public/cloud/package/{token}.tar.xz")
def public_cloud_package(token: str, program: str = "bhyg"):
    from .cloud import cached_local_source_archive, require_package_token

    try:
        require_package_token(token)
    except PermissionError:
        raise HTTPException(404, "not found") from None
    try:
        archive = cached_local_source_archive(program)
    except ValueError:
        raise HTTPException(400, "不支持的抢票工具") from None
    return _cloud_archive_response(
        archive,
        media_type="application/x-xz" if program in {"biliticket", "cppticket"} else "application/gzip",
        filename=(f"ticket-system-{program}.tar.xz" if program in {"biliticket", "cppticket"} else f"ticket-system-{program}.tar.gz"),
    )


@app.get("/public/cloud/source/{token}.tar.gz")
def public_cloud_worker_source(token: str):
    from .cloud import cached_local_worker_source_archive, require_package_token

    try:
        require_package_token(token)
    except PermissionError:
        raise HTTPException(404, "not found") from None
    archive = cached_local_worker_source_archive()
    return _cloud_archive_response(
        archive, media_type="application/gzip", filename="ticket-worker-source.tar.gz"
    )


def _cloud_archive_response(
    archive: str,
    *,
    media_type: str,
    filename: str,
):
    """鉴权留在 API，文件字节通过 Nginx internal location 发送。"""
    cache_dir = os.path.abspath(
        os.environ.get(
            "CLOUD_PACKAGE_CACHE_DIR",
            "/var/cache/nginx/ticket-public/cloud",
        )
    )
    nginx_prefix = os.environ.get(
        "CLOUD_PACKAGE_NGINX_PREFIX", "/_ticket_cloud_packages"
    ).rstrip("/")
    try:
        source = os.path.abspath(archive)
        stat = os.stat(source)
        cached_name = re.sub(r"[^A-Za-z0-9._-]", "-", os.path.basename(filename))
        if not cached_name:
            raise OSError("invalid cloud archive filename")
        cached_path = os.path.join(cache_dir, cached_name)
        os.makedirs(cache_dir, mode=0o700, exist_ok=True)
        cached_stat = os.stat(cached_path) if os.path.isfile(cached_path) else None
        if (
            cached_stat is None
            or cached_stat.st_size != stat.st_size
            or cached_stat.st_mtime_ns != stat.st_mtime_ns
        ):
            temporary = os.path.join(
                cache_dir,
                f".{cached_name}.{os.getpid()}.{threading.get_ident()}",
            )
            try:
                shutil.copy2(source, temporary)
                os.chmod(temporary, 0o644)
                os.replace(temporary, cached_path)
            finally:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass
        return Response(
            status_code=200,
            media_type=media_type,
            headers={
                "X-Accel-Redirect": f"{nginx_prefix}/{cached_name}",
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "private, no-store",
            },
        )
    except OSError as exc:
        # 本地开发或尚未安装 Nginx 时保持可用；生产安装脚本会提前创建缓存目录。
        log.warning("云安装包无法写入 Nginx 缓存，回退 API 传输: %s", exc)
        return FileResponse(archive, media_type=media_type, filename=filename)


_BILIBILI_LOGIN_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    ),
    "Origin": "https://passport.bilibili.com",
    "Referer": "https://passport.bilibili.com/login",
}
_GEETEST_BOOTSTRAP_URL = "https://static.geetest.com/static/tools/gt.js"
_geetest_bootstrap_cache = ""
_geetest_bootstrap_lock = threading.Lock()


def _public_bilibili_phone(value: object) -> str:
    """规范化中国大陆手机号，避免把原始输入透传给上游。"""
    phone = re.sub(r"\D", "", str(value or ""))
    if phone.startswith("86") and len(phone) == 13:
        phone = phone[2:]
    if not re.fullmatch(r"1[3-9]\d{9}", phone):
        raise HTTPException(400, "请输入正确的 11 位中国大陆手机号")
    return phone


class BilibiliPhoneNotBound(RuntimeError):
    """B 站明确表示当前登录账号没有绑定手机号。"""


def _fetch_bilibili_bound_phone(cookies: dict) -> str:
    """读取 B 站账号安全页返回的绑定手机号（B 站会对中间位脱敏）。"""
    import httpx

    try:
        with _public_bilibili_upstream_slot():
            with httpx.Client(timeout=10) as client:
                response = client.get(
                    "https://passport.bilibili.com/x/safecenter/user/info",
                    headers={
                        "User-Agent": _BILIBILI_LOGIN_HEADERS["User-Agent"],
                        "Referer": "https://passport.bilibili.com/account/security",
                        "Cookie": _cookie_text(cookies),
                    },
                )
                payload = response.json()
    except Exception as exc:  # noqa: BLE001
        log.warning("读取 B 站绑定手机号失败: %s", exc)
        raise HTTPException(502, "暂时无法读取 B站绑定手机号，请稍后重试") from None

    account_info = (payload.get("data") or {}).get("account_info") or {}
    if payload.get("code") == 0 and account_info.get("bind_tel") is False:
        raise BilibiliPhoneNotBound()
    masked_phone = re.sub(r"\s", "", str(account_info.get("hide_tel") or ""))
    if masked_phone.startswith("+86"):
        masked_phone = masked_phone[3:]
    elif masked_phone.startswith("86") and len(masked_phone) == 13:
        masked_phone = masked_phone[2:]
    if (
        payload.get("code") != 0
        or not account_info.get("bind_tel")
        or len(masked_phone) != 11
        or "*" not in masked_phone
        or not re.fullmatch(r"1[3-9]\d[\d*]{8}", masked_phone)
    ):
        raise HTTPException(502, "B站未返回绑定手机号，请稍后重试")
    return masked_phone


def _backfill_public_bilibili_phone(account_id: str, cookies: dict) -> None:
    """扫码登录完成后重试补充绑定手机号，不阻塞公开登录响应。"""
    last_error = ""
    try:
        for delay in (2, 8, 30):
            time.sleep(delay)
            try:
                phone = _fetch_bilibili_bound_phone(cookies)
            except BilibiliPhoneNotBound:
                _update_account_fields(
                    account_id,
                    {"phone": "", "phone_status": "unbound"},
                )
                return
            except Exception as exc:  # noqa: BLE001
                last_error = str(getattr(exc, "detail", "") or exc)
                continue
            if _update_account_fields(
                account_id,
                {"phone": phone, "phone_status": "available"},
            ):
                log.info("已在后台补充 B 站绑定手机号: account_id=%s", account_id)
            else:
                log.warning("后台补充 B 站绑定手机号时账号不存在: account_id=%s", account_id)
            return
        _update_account_fields(account_id, {"phone_status": "unavailable"})
        log.warning(
            "后台补充 B 站绑定手机号失败: account_id=%s error=%s",
            account_id,
            last_error or "B站未返回绑定手机号",
        )
    finally:
        with _public_bilibili_phone_backfill_lock:
            _public_bilibili_phone_backfills.discard(account_id)


def _schedule_public_bilibili_phone_backfill(account_id: str, cookies: dict) -> None:
    """同一账号最多保留一个手机号补充任务。"""
    account_id = _canonical_account_id(str(account_id or ""))
    if not account_id:
        return
    with _public_bilibili_phone_backfill_lock:
        if account_id in _public_bilibili_phone_backfills:
            return
        _public_bilibili_phone_backfills.add(account_id)
    try:
        _public_profile_executor.submit(
            _backfill_public_bilibili_phone,
            account_id,
            dict(cookies or {}),
        )
    except Exception:
        with _public_bilibili_phone_backfill_lock:
            _public_bilibili_phone_backfills.discard(account_id)
        raise


def _bilibili_login_cookies(response, client=None) -> dict[str, str]:
    """同时读取响应与客户端 Cookie jar，兼容 Passport 的不同下发方式。"""
    cookies: dict[str, str] = {}
    wanted = {"SESSDATA", "bili_jct", "DedeUserID"}
    for source in (getattr(response, "cookies", None), getattr(client, "cookies", None)):
        if source is None:
            continue
        jar = getattr(source, "jar", None)
        if jar is not None:
            for item in jar:
                if item.name in wanted:
                    cookies[item.name] = item.value
            continue
        try:
            for name, value in source.items():
                if name in wanted:
                    cookies[name] = value
        except (AttributeError, TypeError):
            continue
    return cookies


def _complete_public_bilibili_login(
    cookies: dict,
    owner_admin_id: int,
    phone: str = "",
    *,
    best_effort_phone_lookup: bool = False,
) -> dict:
    """将任意 B 站登录方式收口为同一种账号、公开会话和前端响应。"""
    import httpx

    normalized = _normalize_cookie_dict(cookies or {})
    uid = _safe_int(normalized.get("DedeUserID"))
    if uid <= 0 or not normalized.get("sess_data"):
        raise HTTPException(400, "登录成功但未拿到有效 B 站 Cookie")
    needs_phone_backfill = False
    if phone:
        phone = _public_bilibili_phone(phone)
        phone_status = "available"
    elif best_effort_phone_lookup:
        try:
            phone = _fetch_bilibili_bound_phone(normalized)
            phone_status = "available"
        except BilibiliPhoneNotBound:
            phone = ""
            phone_status = "unbound"
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "扫码登录读取 B 站绑定手机号失败，已转后台重试: uid=%s error=%s",
                uid,
                str(getattr(exc, "detail", "") or exc),
            )
            phone = ""
            phone_status = "pending"
            needs_phone_backfill = True
    else:
        phone = _fetch_bilibili_bound_phone(normalized)
        phone_status = "available"

    username = ""
    vip_status = 0
    vip_type = 0
    vip_label = ""
    vip_due_date = 0
    level_info = {}
    nav_ok = False
    try:
        with _public_bilibili_upstream_slot():
            with httpx.Client(timeout=10) as client:
                nav = client.get(
                    "https://api.bilibili.com/x/web-interface/nav",
                    headers={
                        "User-Agent": _BILIBILI_LOGIN_HEADERS["User-Agent"],
                        "Cookie": _cookie_text(normalized),
                    },
                ).json().get("data", {})
                nav_ok = bool(nav.get("isLogin"))
                username = nav.get("uname", "")
                vip_status = nav.get("vipStatus", 0)
                vip_type = nav.get("vipType", 0)
                vip_label = str((nav.get("vip_label") or {}).get("text") or "").strip()
                vip_due_date = nav.get("vipDueDate", 0)
                level_info = nav.get("level_info") or {}
    except Exception as exc:  # noqa: BLE001
        log.warning("B 站登录成功后读取账号资料失败: uid=%s error=%s", uid, exc)

    account_id = _canonical_account_id("", uid)
    login_at = time.time()
    owner_admin_id = int(owner_admin_id)
    try:
        buyers = _fetch_bilibili_buyers(normalized)
    except Exception as exc:  # noqa: BLE001
        log.warning("B 站登录成功后读取购买人失败: uid=%s error=%s", uid, exc)
        buyers = []
    _save_account_record({
        "account_id": account_id,
        "program": "bhyg",
        "uid": uid,
        "username": username,
        "phone": phone,
        "phone_status": phone_status,
        "cookie": normalized,
        "buyers": buyers,
        "vip_status": vip_status,
        "vip_type": vip_type,
        "vip_label": vip_label,
        "vip_due_date": vip_due_date,
        "level": level_info.get("current_level", 0),
        "level_info": level_info,
        "profile_known": nav_ok,
        "cookie_status": "valid",
        "cookie_error": "",
        "cookie_checked_at": login_at,
        "buyers_checked_at": login_at,
        "last_login_at": login_at,
        "source": "public",
        "owner_admin_id": owner_admin_id,
    })
    repository = PublicTaskRepository(PUBLIC_TASKS_PATH)
    update_owner = getattr(repository, "update_account_owner", None)
    if callable(update_owner):
        update_owner(account_id, owner_admin_id)
    else:
        for existing_task in repository.snapshot():
            if existing_task.get("account_id") != account_id:
                continue
            existing_task["owner_admin_id"] = owner_admin_id
            existing_task["owner_changed_at"] = time.time()
            repository.upsert(existing_task)

    token = secrets.token_urlsafe(32)
    _save_public_session({
        "token": token,
        "account_id": account_id,
        "uid": uid,
        "username": username,
        "phone": phone,
        "phone_status": phone_status,
        "created_at": time.time(),
        "last_seen": time.time(),
        "owner_admin_id": owner_admin_id,
    })
    if needs_phone_backfill:
        _schedule_public_bilibili_phone_backfill(account_id, normalized)
    if _bus:
        _bus.publish({
            "type": "public_user_login",
            "account_id": account_id,
            "uid": uid,
            "username": username,
            "owner_admin_id": owner_admin_id,
        })
    return {
        "status": 0,
        "token": token,
        "account": {
            "account_id": account_id,
            "uid": uid,
            "username": username,
            "phone": phone,
            "phone_status": phone_status,
            "vip_status": vip_status,
            "vip_type": vip_type,
            "vip_label": vip_label,
            "vip_due_date": vip_due_date,
            "level": level_info.get("current_level", 0),
            "level_info": level_info,
            "profile_known": nav_ok,
            "last_login_at": login_at,
        },
        "buyers": [{
            "id": buyer.get("id"),
            "name": buyer.get("name"),
            "tel": buyer.get("tel", ""),
            "personal_id": buyer.get("personal_id", ""),
            "id_type": buyer.get("id_type", 0),
        } for buyer in buyers],
    }


@app.get("/public/bilibili/geetest/bootstrap.js")
def public_geetest_bootstrap():
    """同源转发 GeeTest 启动脚本，规避浏览器对第三方脚本的直接拦截。"""
    import httpx

    global _geetest_bootstrap_cache
    if not _geetest_bootstrap_cache:
        with _geetest_bootstrap_lock:
            if not _geetest_bootstrap_cache:
                try:
                    with _public_bilibili_upstream_slot():
                        response = httpx.get(
                            _GEETEST_BOOTSTRAP_URL,
                            timeout=10,
                            headers={"User-Agent": _BILIBILI_LOGIN_HEADERS["User-Agent"]},
                        )
                        response.raise_for_status()
                        script = response.text
                except Exception as exc:  # noqa: BLE001
                    log.warning("读取 GeeTest 启动脚本失败: %s", exc)
                    raise HTTPException(502, "人机验证组件暂时不可用") from None
                if (
                    "window.initGeetest" not in script
                    or len(script.encode("utf-8")) > 128 * 1024
                ):
                    log.warning("GeeTest 启动脚本内容校验失败")
                    raise HTTPException(502, "人机验证组件内容校验失败")
                _geetest_bootstrap_cache = script
    return Response(
        content=_geetest_bootstrap_cache,
        media_type="application/javascript",
        headers={
            "Cache-Control": "public, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


def public_sms_captcha(
    body: dict | None = None,
    request: Request = None,
):
    """初始化 B 站短信登录所需的人机验证。"""
    import httpx

    _public_authorization(body, request)

    try:
        with _public_bilibili_upstream_slot():
            with httpx.Client(timeout=10, headers=_BILIBILI_LOGIN_HEADERS) as client:
                payload = client.get(
                    "https://passport.bilibili.com/x/passport-login/captcha",
                    params={"source": "main_web"},
                ).json()
    except Exception as exc:  # noqa: BLE001
        log.warning("初始化 B 站人机验证失败: %s", exc)
        raise HTTPException(502, "B 站人机验证暂时不可用，请稍后重试") from None
    if payload.get("code") != 0:
        raise HTTPException(502, payload.get("message") or "B 站人机验证初始化失败")
    data = payload.get("data") or {}
    geetest = data.get("geetest") or {}
    return {
        "captcha_type": data.get("type") or "",
        "captcha_token": data.get("token") or "",
        "geetest": {
            "gt": geetest.get("gt") or "",
            "challenge": geetest.get("challenge") or "",
        },
    }


def public_sms_send(body: dict, request: Request = None):
    """完成人机验证后，请求 B 站向手机号发送短信验证码。"""
    import httpx

    _public_authorization(body, request)

    phone = _public_bilibili_phone(body.get("phone"))
    decision = _public_sms_phone_limiter.check(
        "/public/bilibili/sms/send",
        phone,
    )
    if not decision.allowed:
        raise HTTPException(
            429,
            "该手机号获取验证码过于频繁，请稍后重试",
            headers={"Retry-After": str(decision.retry_after)},
        )
    captcha_token = str(body.get("captcha_token") or "").strip()[:256]
    challenge = str(body.get("challenge") or "").strip()[:512]
    validate = str(body.get("validate") or "").strip()[:512]
    seccode = str(body.get("seccode") or "").strip()[:768]
    if not all((captcha_token, challenge, validate, seccode)):
        raise HTTPException(400, "请先完成人机验证")
    form = {
        "cid": "86",
        "tel": phone,
        "source": "main_web",
        "token": captcha_token,
        "challenge": challenge,
        "validate": validate,
        "seccode": seccode,
    }
    try:
        with _public_bilibili_upstream_slot():
            with httpx.Client(
                timeout=10,
                follow_redirects=False,
                headers=_BILIBILI_LOGIN_HEADERS,
            ) as client:
                response = client.post(
                    "https://passport.bilibili.com/x/passport-login/web/sms/send",
                    data=form,
                )
    except Exception as exc:  # noqa: BLE001
        log.warning("请求 B 站发送短信失败: %s", exc)
        raise HTTPException(502, "B 站短信服务暂时不可用，请稍后重试") from None
    try:
        payload = response.json()
    except ValueError:
        # 只记录诊断元数据和固定分类，避免将用户手机号、验证码或上游响应正文写入日志。
        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type not in {"text/html", "text/plain", "application/json", "application/xml", "text/xml", "application/octet-stream"}:
            content_type = "other" if content_type else "missing"
        prefix = response.content[:8192].lstrip().lower()
        body_kind = "empty" if not response.content.strip() else (
            "html" if content_type == "text/html" or prefix.startswith((b"<!doctype html", b"<html")) else "other"
        )
        marker = "unknown"
        if any(term in prefix for term in (b"too many requests", "请求过于频繁".encode())):
            marker = "rate_limit"
        elif any(term in prefix for term in (b"access denied", b"request blocked", b"forbidden", "访问被拒绝".encode())):
            marker = "access_denied"
        elif any(term in prefix for term in (b"bad gateway", b"service unavailable", b"gateway timeout")):
            marker = "gateway_error"
        log.warning(
            "B 站短信上游响应不是 JSON: status=%d content_type=%s bytes=%d body_kind=%s marker=%s",
            response.status_code, content_type, len(response.content), body_kind, marker,
        )
        raise HTTPException(502, "B 站短信服务暂时不可用，请稍后重试") from None
    if payload.get("code") != 0:
        return {
            "sent": False,
            "code": payload.get("code"),
            "message": payload.get("message") or "验证码发送失败",
            "retry_captcha": True,
        }
    captcha_key = str((payload.get("data") or {}).get("captcha_key") or "")
    if not captcha_key:
        raise HTTPException(502, "B 站未返回短信登录凭证，请重新获取验证码")
    return {
        "sent": True,
        "captcha_key": captcha_key,
        "message": "验证码已发送",
    }


def public_sms_login(body: dict, request: Request = None):
    """使用手机号、短信验证码登录 B 站并签发本站公开会话。"""
    import httpx

    owner = _public_authorization(body, request)

    phone = _public_bilibili_phone(body.get("phone"))
    code = re.sub(r"\D", "", str(body.get("code") or ""))
    captcha_key = str(body.get("captcha_key") or "").strip()[:512]
    if not re.fullmatch(r"\d{4,8}", code):
        raise HTTPException(400, "请输入短信中的验证码")
    if not captcha_key:
        raise HTTPException(400, "验证码已失效，请重新获取")
    captcha_key_id = hashlib.sha256(captcha_key.encode("utf-8")).hexdigest()
    decision = _public_sms_login_key_limiter.check(
        "/public/bilibili/sms/login",
        captcha_key_id,
    )
    if not decision.allowed:
        raise HTTPException(
            429,
            "短信验证码尝试次数过多，请重新获取验证码",
            headers={"Retry-After": str(decision.retry_after)},
        )
    try:
        with _public_bilibili_upstream_slot():
            with httpx.Client(
                timeout=10,
                follow_redirects=False,
                headers=_BILIBILI_LOGIN_HEADERS,
            ) as client:
                response = client.post(
                    "https://passport.bilibili.com/x/passport-login/web/login/sms",
                    data={
                        "cid": "86",
                        "tel": phone,
                        "code": code,
                        "source": "main_web",
                        "captcha_key": captcha_key,
                        "keep": "true",
                    },
                )
                payload = response.json()
                cookies = _bilibili_login_cookies(response, client)
    except Exception as exc:  # noqa: BLE001
        log.warning("请求 B 站短信登录失败: %s", exc)
        raise HTTPException(502, "B 站登录服务暂时不可用，请稍后重试") from None
    if payload.get("code") != 0:
        return {
            "status": payload.get("code"),
            "message": payload.get("message") or "短信登录失败",
        }
    data = payload.get("data") or {}
    if _safe_int(data.get("status")) != 0:
        return {
            "status": _safe_int(data.get("status"), -1),
            "message": data.get("message") or "B 站要求进一步验证，请重新获取验证码",
        }
    return _complete_public_bilibili_login(cookies, owner["id"], phone=phone)


def public_qr_gen(body: dict, request: Request = None):
    import httpx

    _public_authorization(body, request)

    headers = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com"}
    with _public_bilibili_upstream_slot():
        with httpx.Client(timeout=10, headers=headers) as client:
            r = client.get("https://passport.bilibili.com/x/passport-login/web/qrcode/generate")
            data = r.json().get("data", {})
    url = data.get("url", "")
    return {"qrcode_key": data.get("qrcode_key", ""), "url": url, "qr_data_url": _qr_data_url(url, box_size=9)}


def public_qr_poll(body: dict, request: Request = None):
    """公开扫码轮询。登录成功后保存服务端账号，只返回 public token。"""
    import httpx

    owner = _public_authorization(body, request)

    qrcode_key = body.get("qrcode_key", "")
    if not qrcode_key:
        raise HTTPException(400, "缺少 qrcode_key")
    headers = {"User-Agent": "Mozilla/5.0", "Referer": "https://passport.bilibili.com/login"}
    with _public_bilibili_upstream_slot():
        with httpx.Client(timeout=10, follow_redirects=False, headers=headers) as client:
            r = client.get(
                "https://passport.bilibili.com/x/passport-login/web/qrcode/poll",
                params={"qrcode_key": qrcode_key},
            )
            login_cookies = _bilibili_login_cookies(r, client)
    data = r.json().get("data", {})
    code = data.get("code", -1)
    if code != 0:
        return {"status": code, "message": data.get("message", "")}

    if not login_cookies.get("DedeUserID") and data.get("mid"):
        login_cookies["DedeUserID"] = str(data.get("mid"))
    return _complete_public_bilibili_login(
        login_cookies,
        owner["id"],
        best_effort_phone_lookup=True,
    )


def _public_session(token: str) -> dict:
    sess = PublicSessionRepository(PUBLIC_SESSIONS_PATH).touch(token)
    if not sess:
        raise HTTPException(401, "登录已失效，请重新登录")
    return sess


def _load_public_bilibili_account(account_id: str):
    from .config import load_account

    return load_account(account_id)


def public_bilibili_account_status(body: dict):
    """只读取本地账号资料，供登录页同步后台补充结果。"""
    sess = _public_session(body.get("token", ""))
    account = _load_public_bilibili_account(sess["account_id"])
    if not account:
        raise HTTPException(404, "账号不存在")
    phone = str(account.phone or "")
    phone_status = str(account.phone_status or "unknown")
    if phone and phone_status in {"", "unknown", "pending", "unavailable"}:
        phone_status = "available"
    return {
        "account": {
            "account_id": account.account_id,
            "uid": account.uid,
            "username": account.username,
            "vip_status": account.vip_status,
            "level": account.level,
            "profile_known": account.profile_known,
            "phone": phone,
            "phone_status": phone_status,
        },
    }


def public_buyer_list(body: dict):
    sess = _public_session(body.get("token", ""))
    buyers = _refresh_bilibili_buyers_for_account(sess["account_id"])
    return {"buyers": [{
        "id": b.get("id"),
        "name": b.get("name"),
        "tel": b.get("tel", ""),
        "personal_id": b.get("personal_id", ""),
        "id_type": b.get("id_type", 0),
    } for b in buyers]}


@app.post("/public/bilibili/event/info")
async def public_event_info_route(body: dict):
    return await _run_public_upstream(public_event_info, body)


@app.post("/public/bilibili/sms/captcha")
async def public_sms_captcha_route(body: dict | None = None, request: Request = None):
    return await _run_public_upstream(public_sms_captcha, body, request)


@app.post("/public/bilibili/sms/send")
async def public_sms_send_route(body: dict, request: Request = None):
    return await _run_public_upstream(public_sms_send, body, request)


@app.post("/public/bilibili/sms/login")
async def public_sms_login_route(body: dict, request: Request = None):
    return await _run_public_upstream(public_sms_login, body, request)


@app.post("/public/bilibili/qr/gen")
async def public_qr_gen_route(body: dict, request: Request = None):
    return await _run_public_upstream(public_qr_gen, body, request)


@app.post("/public/bilibili/qr/poll")
async def public_qr_poll_route(body: dict, request: Request = None):
    return await _run_public_upstream(public_qr_poll, body, request)


@app.post("/public/bilibili/buyer/list")
async def public_buyer_list_route(body: dict):
    return await _run_public_upstream(public_buyer_list, body)


@app.post("/public/bilibili/account/status")
async def public_bilibili_account_status_route(body: dict):
    return await _run_public_state(public_bilibili_account_status, body)


@app.post("/public/logout")
def public_logout(body: dict):
    token = body.get("token", "")
    PublicSessionRepository(PUBLIC_SESSIONS_PATH).revoke(token)
    return {"status": "ok"}


REVIEW_PUBLIC_TASK_STATUSES = {
    "pending_review", "approved", "provision_queued", "provisioning", "worker_booting",
    "dispatching", "provision_failed", "dispatch_failed", "rejected",
}
ACTIVE_PUBLIC_TASK_STATUSES = {
    "pending_review", "approved", "provision_queued", "provisioning", "worker_booting", "dispatching",
    "queued", "running", "stopped", "stop_requested", "submitted",
    "provision_failed", "dispatch_failed", "instance_stopping",
    "instance_stopped", "instance_stop_failed", "instance_starting",
}
TERMINAL_PUBLIC_TASK_STATUSES = {"success", "failed", "cancelled", "terminated", "rejected"}
TICKET_PROGRAMS = {"bhyg", "biliticket"}
WORKER_HEARTBEAT_OFFLINE_AFTER = 20.0


def _default_ticket_program(id_bind: object) -> str:
    """实名票优先使用 Biliticket；非实名票按工具兼容性回退 BHYG。"""
    return "biliticket" if _safe_int(id_bind, 0) in (1, 2) else "bhyg"


def _normalize_ticket_program(value: object, *, default: str = "bhyg") -> str:
    program = str(value or default).strip().lower()
    if program not in TICKET_PROGRAMS:
        raise HTTPException(
            400,
            f"未知抢票工具 {program!r}，可用：{', '.join(sorted(TICKET_PROGRAMS))}",
        )
    return program


def _task_program(task: dict) -> str:
    assign_body = task.get("assign_body")
    saved = assign_body.get("program") if isinstance(assign_body, dict) else ""
    return _normalize_ticket_program(task.get("program") or saved or "bhyg")


def _validate_task_program_compatibility(task: dict, program: str) -> None:
    if program == "biliticket" and int(task.get("id_bind", 1)) not in (1, 2):
        raise HTTPException(400, "Biliticket 1.3.1 仅支持实名非邮寄票，请选择 BHYG")


def _public_task_signature(account_id: str, body: dict, project_id: int, screen_id: int, sku_id: int) -> str:
    id_bind = int(body.get("id_bind", 1))
    if id_bind == 0:
        buyers_key = {
            "contact_name": str(body.get("contact_name", "")).strip(),
            "contact_tel": str(body.get("contact_tel", "")).strip(),
            "count": int(body.get("count") or 1),
        }
    else:
        buyers_key = {"buyer_ids": sorted([int(x) for x in body.get("buyer_ids", [])])}
    key = {
        "account_id": account_id,
        "project_id": project_id,
        "screen_id": screen_id,
        "sku_id": sku_id,
        "id_bind": id_bind,
        "action": body.get("action", "rush"),
        "sale_date": str(body.get("sale_date") or "").strip(),
        **buyers_key,
    }
    return json.dumps(key, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _find_active_public_task(signature: str) -> Optional[dict]:
    if not signature:
        return None
    candidates = (
        PublicTaskRepository(PUBLIC_TASKS_PATH).active_signature(
            signature,
            ACTIVE_PUBLIC_TASK_STATUSES,
        )
        if postgres_enabled()
        else reversed(_public_task_snapshot())
    )
    active = [
        task for task in candidates
        if task.get("signature") == signature
        and task.get("status", "queued") in ACTIVE_PUBLIC_TASK_STATUSES
    ]
    workers = _public_task_worker_snapshot(active) if _bus else {}
    for task in active:
        worker_id = task.get("worker_id", "")
        if not worker_id:
            return task
        if worker_id and worker_id not in workers:
            continue
        if worker_id and workers.get(worker_id, {}).get("status") == "offline":
            continue
        return task
    return None


def _find_open_public_task(signature: str) -> Optional[dict]:
    """查找配置相同且尚未结束的最近申请，不受 Worker 在线状态影响。"""
    if not signature:
        return None
    candidates = (
        PublicTaskRepository(PUBLIC_TASKS_PATH).active_signature(
            signature,
            ACTIVE_PUBLIC_TASK_STATUSES,
        )
        if postgres_enabled()
        else reversed(_public_task_snapshot())
    )
    for task in candidates:
        if (
            task.get("signature") == signature
            and task.get("status", "queued") in ACTIVE_PUBLIC_TASK_STATUSES
        ):
            return task
    return None


def _update_public_task_xianyu_order(task: dict, xianyu_order_id: str) -> dict | None:
    """仅更新同配置申请的闲鱼订单号，不改变审核、Worker 或运行状态。"""
    task_id = str(task.get("task_id") or "")
    signature = str(task.get("signature") or "")
    changed_at = time.time()

    def update(current: dict) -> bool:
        if (
            current.get("signature") != signature
            or current.get("status", "queued") not in ACTIVE_PUBLIC_TASK_STATUSES
        ):
            return False
        current["xianyu_order_id"] = xianyu_order_id
        current["updated_at"] = changed_at
        current["resubmitted_at"] = changed_at
        return True

    repository = PublicTaskRepository(PUBLIC_TASKS_PATH)
    if not repository.mutate_task(task_id, update):
        return None
    updated = repository.find_task(task_id)
    archive = getattr(_store, "record_application", None) if _store else None
    if updated and callable(archive):
        archive(updated)
    return updated


def _update_public_tasks_for_worker(worker_id: str, status: str, **extra) -> int:
    if not worker_id:
        return 0
    now = time.time()

    def update(task: dict) -> bool:
        if task.get("status") in TERMINAL_PUBLIC_TASK_STATUSES:
            return False
        task["status"] = status
        task["updated_at"] = now
        task.update(extra)
        return True

    return PublicTaskRepository(PUBLIC_TASKS_PATH).mutate_worker(
        worker_id,
        update,
    )


def _public_task_assign_body(task: dict) -> dict:
    """从用户任务记录恢复可重新派发的 assign body。"""
    saved = task.get("assign_body")
    if isinstance(saved, dict) and saved:
        return dict(saved)
    signature = {}
    try:
        signature = json.loads(task.get("signature") or "{}")
    except json.JSONDecodeError:
        signature = {}
    return {
        "account_id": task.get("account_id", ""),
        "buyer_ids": signature.get("buyer_ids", task.get("buyer_ids", [])),
        "project_id": int(task.get("project_id") or signature.get("project_id") or 0),
        "screen_id": int(task.get("screen_id") or signature.get("screen_id") or 0),
        "sku_id": int(task.get("sku_id") or signature.get("sku_id") or 0),
        "pay_money": int(task.get("pay_money") or 0),
        "unit_price": int(task.get("unit_price") or 0),
        "deadline": task.get("deadline", ""),
        "screen_name": task.get("screen_name", ""),
        "sku_desc": task.get("sku_desc", ""),
        "label": task.get("label", ""),
        "program": _task_program(task),
        "action": signature.get("action", task.get("action", "rush")),
        "id_bind": int(1 if signature.get("id_bind", task.get("id_bind", 1)) is None else signature.get("id_bind", task.get("id_bind", 1))),
        "contact_name": signature.get("contact_name", task.get("contact_name", "")),
        "contact_tel": signature.get("contact_tel", task.get("contact_tel", "")),
        "count": int(signature.get("count", task.get("count") or 1) or 1),
        "enable_check_stock": False,
        "check_interval": float(task.get("check_interval", 3.0)),
        "retry_interval": float((task.get("params") or {}).get("order_interval", 0.3)),
        "after_sale_begin_delay": float((task.get("params") or {}).get("after_sale_begin_delay", 0.0)),
        "debug": bool((task.get("params") or {}).get("debug", True)),
        "stock_check_available_delay": float(task.get("stock_check_available_delay", 0.0)),
        "delta": float(task.get("delta", 0.05)),
        "prefill_phone": task.get("prefill_phone", ""),
        "push_config": task.get("push_config") or {"push_actions": []},
        "sale_date": task.get("sale_date", ""),
        "max_per_order": task.get("max_per_order", 1),
        "ticket_status": task.get("ticket_status", ""),
        "hot_project": bool(task.get("hot_project", False)),
        "buyer_info": task.get("buyer_info", ""),
        "advanced_mode": bool(task.get("advanced_mode", False)),
    }


def _public_task_buyers_snapshot(account_id: str, buyer_ids: list) -> list[dict]:
    from .config import load_account

    acc = load_account(account_id)
    if not acc:
        return []
    selected = set(int(x) for x in (buyer_ids or []) if str(x).isdigit())
    buyers = acc.buyers if not selected else [b for b in acc.buyers if int(b.id) in selected]
    return [{
        "id": b.id,
        "name": b.name,
        "tel": b.tel,
        "personal_id": b.personal_id,
    } for b in buyers]


def _public_task_account(task: dict, accounts: dict | None = None):
    """读取任务关联的 B 站账号；查询时可复用同一份账号快照。"""
    if accounts is None:
        from .config import load_account
        return load_account(
            _canonical_account_id(str(task.get("account_id") or ""))
        )
    account_id = _canonical_account_id(str(task.get("account_id") or ""))
    return accounts.get(account_id)


def _public_task_account_owner_id(
    task: dict,
    accounts: dict | None = None,
) -> int:
    """公开查询权限跟随账号当前归属，兼容历史上代建任务归属错误的数据。"""
    account = _public_task_account(task, accounts)
    if account:
        return int(account.owner_admin_id or _task_owner_id(task))
    return _task_owner_id(task)


def _public_task_account_phone(
    task: dict,
    accounts: dict | None = None,
) -> str:
    """返回 B 站登录账号绑定手机号，任务快照仅作为账号已删除时的兜底。"""
    account = _public_task_account(task, accounts)
    current = str(getattr(account, "phone", "") or "").strip()
    return current or str(task.get("account_phone") or "").strip()


def _public_bound_phone_matches(bound_phone: str, phone: str) -> bool:
    """手机号查找只接受完整的绑定号码。扫码留下的脱敏号码需通过登录账号查找。"""
    candidate = str(phone or "").strip()
    bound = re.sub(r"\s", "", str(bound_phone or ""))
    if bound.startswith("+86"):
        bound = bound[3:]
    elif bound.startswith("86") and len(bound) == 13:
        bound = bound[2:]
    return bool(re.fullmatch(r"1[3-9]\d{9}", bound) and candidate == bound)


def _public_task_matches_phone(
    task: dict,
    phone: str,
    accounts: dict | None = None,
) -> bool:
    task_phone = str(
        task.get("query_phone")
        or task.get("account_phone")
        or ""
    ).strip()
    if task_phone:
        return _public_bound_phone_matches(task_phone, phone)
    return _public_bound_phone_matches(
        _public_task_account_phone(task, accounts),
        phone,
    )


def _public_task_public_view(task: dict) -> dict:
    item = dict(task)
    item.pop("assign_body", None)
    if "available_buyers" not in item:
        item["available_buyers"] = _public_task_buyers_snapshot(item.get("account_id", ""), [])
    return item


def _public_task_payload_to_assign_body(task: dict, body: dict) -> dict:
    from .config import load_bhyg_settings

    assign_body = _public_task_assign_body(task)
    bhyg_params = load_bhyg_settings()
    for key in (
        "project_id", "screen_id", "sku_id", "pay_money", "deadline",
        "project_name", "screen_name", "sku_desc", "label", "action", "id_bind",
        "contact_name", "contact_tel", "count", "prefill_phone",
        "check_interval", "stock_check_available_delay", "delta",
        "sale_date",
    ):
        if key in body:
            assign_body[key] = body[key]
    if "buyer_ids" in body:
        assign_body["buyer_ids"] = body.get("buyer_ids") or []
    assign_body["program"] = _task_program(task)
    assign_body["retry_interval"] = float(bhyg_params["order_interval"])
    assign_body["after_sale_begin_delay"] = float(bhyg_params["after_sale_begin_delay"])
    assign_body["debug"] = bool(bhyg_params.get("debug", True))
    # 推送已统一由 Collector 按管理员配置执行，禁止继续交给 BHYG 进程，避免重复推送。
    assign_body["push_config"] = {"push_actions": []}
    assign_body["project_id"] = int(assign_body.get("project_id") or 0)
    assign_body["screen_id"] = int(assign_body.get("screen_id") or 0)
    assign_body["sku_id"] = int(assign_body.get("sku_id") or 0)
    assign_body["pay_money"] = int(assign_body.get("pay_money") or 0)
    id_bind_raw = assign_body.get("id_bind", 1)
    assign_body["id_bind"] = int(1 if id_bind_raw is None else id_bind_raw)
    assign_body["count"] = int(assign_body.get("count") or 1)
    has_ticket_snapshot = all(assign_body.get(k) for k in ("screen_name", "sku_desc", "deadline", "pay_money"))
    try:
        ticket_meta = _validate_public_ticket_payload(
            assign_body,
            assign_body["project_id"],
            assign_body["screen_id"],
            assign_body["sku_id"],
            account_id=str(task.get("account_id") or ""),
        )
    except Exception as exc:
        if isinstance(exc, HTTPException) and exc.status_code in (401, 403):
            raise
        if not has_ticket_snapshot:
            raise
        ticket_meta = None
    if ticket_meta:
        assign_body["project_name"] = ticket_meta["project_name"]
        assign_body["id_bind"] = ticket_meta["id_bind"]
        assign_body["screen_name"] = ticket_meta["screen_name"]
        assign_body["sku_desc"] = ticket_meta["sku_desc"]
        assign_body["deadline"] = ticket_meta["sale_start"]
        assign_body["pay_money"] = ticket_meta["pay_money"]
        assign_body["unit_price"] = ticket_meta["unit_price"]
        assign_body["count"] = ticket_meta["count"]
        assign_body["sale_date"] = ticket_meta["sale_date"]
        assign_body["max_per_order"] = ticket_meta["max_per_order"]
        assign_body["ticket_status"] = ticket_meta["ticket_status"]
        assign_body["hot_project"] = ticket_meta["hot_project"]
        assign_body["buyer_info"] = ticket_meta["buyer_info"]
    else:
        if "max_per_order" in assign_body:
            assign_body["max_per_order"] = max(1, int(assign_body.get("max_per_order") or 1))
        else:
            assign_body["max_per_order"] = int(assign_body["count"] or 1)
        assign_body["ticket_status"] = assign_body.get("ticket_status", "")
    return assign_body


def _cloud_worker_id(task_id: str) -> str:
    suffix = "".join(ch if ch.isalnum() else "-" for ch in task_id)[-30:]
    return f"cloud-worker-{suffix or secrets.token_hex(4)}"


def _replacement_cloud_worker_id(task_id: str) -> str:
    return f"{_cloud_worker_id(task_id)}-{secrets.token_hex(3)}"


def _wait_for_worker_online(worker_id: str, timeout: float) -> Optional[dict]:
    deadline = time.time() + max(0, timeout)
    while time.time() <= deadline:
        worker = _public_task_worker_snapshot([{"worker_id": worker_id}]).get(worker_id)
        if worker and worker.get("status") != "offline":
            return worker
        time.sleep(2)
    return None


def _task_allows_cloud_activation(target: dict, worker_id: str) -> bool:
    cloud = target.get("cloud") or {}
    return bool(
        target.get("worker_id") == worker_id
        and not target.get("job_id")
        and target.get("status") not in TERMINAL_PUBLIC_TASK_STATUSES
        and not cloud.get("release_requested_at")
        and not cloud.get("released_at")
    )


def _dispatch_public_task_to_worker(target: dict, worker_id: str) -> dict:
    assign_body = _public_task_assign_body(target)
    if not assign_body.get("pay_money") or not assign_body.get("deadline"):
        raise HTTPException(400, "该任务缺少原始抢票参数，不能派发")
    assigned = assign_worker(worker_id, assign_body)
    target["worker_id"] = worker_id
    target["job_id"] = assigned["job_id"]
    target["assign_body"] = assign_body
    target["status"] = "queued"
    target["dispatched_at"] = time.time()
    target.pop("dispatch_error", None)
    _upsert_public_task(target)
    _record_admin_operation("public_task_dispatched", task=target, detail=f"派发 job {assigned['job_id']}")
    if _bus:
        _bus.publish({
            "type": "public_task_dispatched",
            "task_id": target.get("task_id"),
            "worker_id": worker_id,
            "job_id": assigned["job_id"],
        })
    return assigned


def _dispatch_ready_public_task(task_id: str, worker_id: str) -> Optional[dict]:
    target = _find_public_task(task_id)
    if not _task_allows_cloud_activation(target, worker_id):
        return None
    worker = _public_task_worker_snapshot([target]).get(worker_id)
    if not worker or worker.get("status") == "offline":
        return None
    target["status"] = "dispatching"
    target["updated_at"] = time.time()
    _upsert_public_task(target)
    return _dispatch_public_task_to_worker(target, worker_id)


def _schedule_public_task_dispatch(task_id: str, worker_id: str, timeout: float) -> None:
    def _runner() -> None:
        try:
            target = _find_public_task(task_id)
            if not _task_allows_cloud_activation(target, worker_id):
                return
            cloud = target.get("cloud") or {}
            if cloud.get("instance_id") and not cloud.get("redis_firewall_allowed_at"):
                from .cloud import AliyunEcsClient

                _ensure_cloud_redis_firewall(AliyunEcsClient(), target, cloud)
            target = _find_public_task(task_id)
            if not _task_allows_cloud_activation(target, worker_id):
                return
            worker = _wait_for_worker_online(worker_id, timeout=timeout)
            if worker:
                _dispatch_ready_public_task(task_id, worker_id)
                return
            target = _find_public_task(task_id)
            if _task_allows_cloud_activation(target, worker_id):
                target["status"] = "dispatch_failed"
                target["dispatch_error"] = f"云 worker 在 {int(timeout)} 秒内未上线"
                target["updated_at"] = time.time()
                _upsert_public_task(target)
        except Exception as exc:  # noqa: BLE001
            try:
                target = _find_public_task(task_id)
                if _task_allows_cloud_activation(target, worker_id):
                    target["status"] = "dispatch_failed"
                    target["dispatch_error"] = str(exc)
                    target["updated_at"] = time.time()
                    _upsert_public_task(target)
            except Exception:
                pass
        finally:
            with _cloud_activation_lock:
                _cloud_activation_workers.discard(worker_id)

    with _cloud_activation_lock:
        if worker_id in _cloud_activation_workers:
            return
        _cloud_activation_workers.add(worker_id)
    threading.Thread(target=_runner, name=f"public-dispatch-{worker_id}", daemon=True).start()


def _normalize_released_public_tasks(now: float | None = None) -> int:
    """Repair snapshots whose cloud instance is gone but status is still active."""
    repository = PublicTaskRepository(PUBLIC_TASKS_PATH)
    changed = 0
    updated_at = float(now if now is not None else time.time())

    for snapshot in repository.snapshot():
        task_id = str(snapshot.get("task_id") or "")
        if not task_id:
            continue
        cloud = snapshot.get("cloud") or {}
        status = str(snapshot.get("status") or "")
        has_terminal_release = bool(
            cloud.get("released_at")
            and (cloud.get("release_reason") or snapshot.get("terminated_at"))
        )
        if not has_terminal_release or status in TERMINAL_PUBLIC_TASK_STATUSES:
            continue

        def normalize(task: dict) -> bool:
            current_cloud = task.get("cloud") or {}
            current_status = str(task.get("status") or "")
            has_current_terminal_release = bool(
                current_cloud.get("released_at")
                and (
                    current_cloud.get("release_reason")
                    or task.get("terminated_at")
                )
            )
            if (
                not has_current_terminal_release
                or current_status in TERMINAL_PUBLIC_TASK_STATUSES
            ):
                return False
            release_reason = str(
                current_cloud.get("release_reason") or "cloud_released"
            )
            if release_reason == "job_success":
                task["status"] = "success"
                task["reason"] = "ok"
            else:
                task["status"] = "terminated"
                task["reason"] = (
                    "manual_cloud_release"
                    if release_reason == "manual"
                    else release_reason
                )
                task["terminated_at"] = task.get("terminated_at") or float(
                    current_cloud.get("released_at") or updated_at
                )
            task["updated_at"] = updated_at
            return True

        if repository.mutate_task(task_id, normalize):
            changed += 1

    if changed:
        log.warning("已修复 %s 条云实例已释放但状态未终止的公开任务", changed)
    return changed


def _resume_pending_cloud_operations() -> None:
    """API 重启后恢复停机任务，待释放队列由后台循环继续处理。"""
    try:
        for target in _public_task_snapshot():
            cloud = target.get("cloud") or {}
            instance_id = str(cloud.get("instance_id") or "")
            if (target.get("status") == "instance_stopping" and instance_id
                    and not cloud.get("release_requested_at")):
                _schedule_cloud_instance_stop(
                    str(target.get("task_id") or ""),
                    instance_id,
                )
    except Exception as exc:  # noqa: BLE001
        log.error("恢复云任务后台操作失败: %s", exc)


def _queue_worker_boot_replacement(
    repository: PublicTaskRepository,
    snapshot: dict,
    current: float,
) -> dict | None:
    """Worker首次上线超时后排队补建一次；实际删机和创建仍由独立服务执行。"""
    task_id = str(snapshot.get("task_id") or "")
    old_worker_id = str(snapshot.get("worker_id") or "")
    replacement_count = max(0, int(snapshot.get("boot_replacement_count") or 0))
    if not task_id or replacement_count >= 1:
        return None
    new_worker_id = _replacement_cloud_worker_id(task_id)
    cloud = dict(snapshot.get("cloud") or {})
    cloud["worker_boot_timeout_at"] = current
    queued = repository.transition(
        task_id,
        expected_statuses={"worker_booting", "instance_starting"},
        status="provision_queued",
        fields={
            "worker_id": new_worker_id,
            "job_id": "",
            "cloud": cloud,
            "boot_replacement_count": replacement_count + 1,
            "replace_cloud_before_provision": True,
            "provision_retry_count": 0,
            "provision_queued_at": current,
            "dispatch_error": "云 worker 5分钟内未上线，正在自动释放并补建一次",
            "updated_at": current,
        },
        remove_fields={
            "worker_boot_deadline",
            "provision_retry_not_before",
            "provision_retry_kind",
            "provision_retry_error",
            "provision_retry_scheduled_at",
        },
    )
    if not queued:
        return None
    _record_admin_operation(
        "cloud_worker_boot_replacement_queued",
        task=queued,
        detail=f"Worker 5分钟未上线，自动补建 {old_worker_id} -> {new_worker_id}",
    )
    if _bus:
        _bus.publish(
            {
                "type": "cloud_worker_boot_replacement_queued",
                "task_id": task_id,
                "old_worker_id": old_worker_id,
                "worker_id": new_worker_id,
            }
        )
    return queued


def _reconcile_cloud_activations_once(now: float | None = None) -> int:
    """用一个轻量扫描代替每台 ECS 一个等待线程。"""
    current = float(now if now is not None else time.time())
    changed = 0
    repository = PublicTaskRepository(PUBLIC_TASKS_PATH)
    statuses = {"worker_booting", "instance_starting"}
    starting = (
        repository.list_tasks(statuses=statuses) if postgres_enabled()
        else [task for task in repository.snapshot() if task.get("status") in statuses]
    )
    workers = _public_task_worker_snapshot(starting)
    for snapshot in starting:
        if (snapshot.get("cloud") or {}).get("release_requested_at"):
            continue
        if snapshot.get("job_id"):
            continue
        task_id = str(snapshot.get("task_id") or "")
        worker_id = str(snapshot.get("worker_id") or "")
        if not task_id or not worker_id:
            continue
        with _cloud_activation_lock:
            if worker_id in _cloud_activation_workers:
                continue
        worker = workers.get(worker_id)
        if worker and worker.get("status") != "offline":
            try:
                changed += int(bool(_dispatch_ready_public_task(task_id, worker_id)))
            except Exception as exc:  # noqa: BLE001
                repository.transition(
                    task_id,
                    expected_statuses={"worker_booting", "instance_starting", "dispatching"},
                    status="dispatch_failed",
                    fields={"dispatch_error": str(exc), "updated_at": current},
                )
            continue
        deadline = float(snapshot.get("worker_boot_deadline") or 0)
        if deadline and current >= deadline:
            replacement = _queue_worker_boot_replacement(
                repository,
                snapshot,
                current,
            )
            if replacement:
                changed += 1
                continue
            failed = repository.transition(
                task_id,
                expected_statuses={"worker_booting", "instance_starting"},
                status="dispatch_failed",
                fields={
                    "dispatch_error": "云 worker 5分钟内仍未上线，自动补建次数已用完",
                    "updated_at": current,
                },
            )
            changed += int(bool(failed))
            if failed:
                instance_id = str((failed.get("cloud") or {}).get("instance_id") or "")
                if instance_id:
                    _schedule_cloud_instance_release(
                        task_id,
                        instance_id,
                        reason="worker_boot_timeout",
                    )
    return changed


def _start_cloud_activation_reconciler() -> None:
    global _cloud_reconcile_thread
    if _cloud_reconcile_thread and _cloud_reconcile_thread.is_alive():
        return
    _cloud_reconcile_stop.clear()

    def run() -> None:
        while not _cloud_reconcile_stop.wait(2.0):
            try:
                _reconcile_cloud_releases_once()
            except Exception as exc:  # noqa: BLE001
                log.error("恢复待释放云任务失败: %s", type(exc).__name__)
            try:
                from .cpp_business.cloud_execution import reconcile_success_releases
                from .cpp_business.router import repository as cpp_repository
                reconcile_success_releases(cpp_repository)
            except Exception as exc:
                log.error("恢复 CPP 待释放实例失败: %s", type(exc).__name__)
            try:
                _reconcile_cloud_activations_once()
            except Exception as exc:  # noqa: BLE001
                log.error("云 worker 激活扫描失败: %s", exc)

    _cloud_reconcile_thread = threading.Thread(
        target=run,
        name="cloud-activation-reconciler",
        daemon=True,
    )
    _cloud_reconcile_thread.start()


def _stop_cloud_activation_reconciler() -> None:
    global _cloud_reconcile_thread
    _cloud_reconcile_stop.set()
    if _cloud_reconcile_thread:
        _cloud_reconcile_thread.join(timeout=3)
    _cloud_reconcile_thread = None


def _replace_public_task_cloud_server(target: dict) -> dict:
    from .cloud import AliyunEcsClient, delete_redis_firewall_for_ip
    from .config import delete_worker_decl
    from .models import ControlSignal

    if target.get("status") in TERMINAL_PUBLIC_TASK_STATUSES:
        raise HTTPException(409, "该任务已终止，不能重新派发")
    if target.get("status") in {"provisioning", "worker_booting", "dispatching"}:
        raise HTTPException(409, "云服务器正在启动或派发中，请勿重复创建；启动失败后系统会显示重新派发")

    task_id = str(target.get("task_id") or "")
    previous_status = str(target.get("status") or "queued")
    repository = PublicTaskRepository(PUBLIC_TASKS_PATH)
    claimed = repository.transition(
        task_id,
        expected_statuses={previous_status},
        status="provisioning",
        fields={"updated_at": time.time()},
    )
    if not claimed:
        raise HTTPException(409, "任务状态已变化，请刷新后重试")
    target = claimed
    old_worker_id = str(target.get("worker_id") or "")
    old_job_id = str(target.get("job_id") or "")
    old_cloud = dict(target.get("cloud") or {})
    old_instance_id = str(old_cloud.get("instance_id") or "")
    reuse_failed_worker = bool(
        previous_status == "provision_failed"
        and old_worker_id
        and not old_job_id
        and not old_instance_id
    )
    client = AliyunEcsClient()

    if old_job_id:
        _drop_public_task_job(target)
    if old_worker_id and _bus:
        if old_job_id:
            _bus.push_signal(ControlSignal(
                signal="cancel",
                worker_id=old_worker_id,
                job_id=old_job_id,
                reason="server_replaced",
                detail="管理员重新派发，更换云服务器",
            ))
        _bus.push_signal(ControlSignal(
            signal="shutdown",
            worker_id=old_worker_id,
            job_id=old_job_id,
            reason="server_replaced",
            detail="管理员重新派发，更换云服务器",
        ))
        _bus.forget_worker(old_worker_id)
    if old_worker_id and not reuse_failed_worker:
        _deleted_workers.add(old_worker_id)
        delete_worker_decl(old_worker_id)
        _reload_worker_configs()
    elif reuse_failed_worker:
        _deleted_workers.discard(old_worker_id)

    if old_instance_id and not old_cloud.get("released_at"):
        try:
            resp = client.delete_instance(old_instance_id, force=True)
            public_ip = old_cloud.get("public_ip", "")
            if public_ip:
                old_cloud["redis_firewall_delete"] = delete_redis_firewall_for_ip(public_ip)
                old_cloud["redis_firewall_deleted_at"] = time.time()
            old_cloud.update({
                "released_at": time.time(),
                "release_reason": "server_replaced",
                "release_response": resp,
            })
        except Exception as exc:  # noqa: BLE001
            old_cloud.update({"release_error": str(exc), "release_error_at": time.time()})
            repository.transition(
                task_id,
                expected_statuses={"provisioning"},
                status=previous_status,
                fields={"cloud": old_cloud, "updated_at": time.time()},
            )
            raise HTTPException(500, f"更换服务器前释放旧 ECS 失败：{exc}") from exc

    cloud_history = target.get("cloud_history")
    if not isinstance(cloud_history, list):
        cloud_history = []
    if old_cloud:
        old_cloud["replaced_at"] = time.time()
        cloud_history.append(old_cloud)

    new_worker_id = (
        old_worker_id
        if reuse_failed_worker
        else _replacement_cloud_worker_id(task_id)
    )
    new_cloud: dict = {"program": _task_program(target)}
    replacement_fields = {
        "worker_id": new_worker_id,
        "job_id": "",
        "cloud": new_cloud,
        "cloud_history": cloud_history[-10:],
        "redispatched_at": time.time(),
        "updated_at": time.time(),
    }
    target = repository.transition(
        task_id,
        expected_statuses={"provisioning"},
        status="provisioning",
        fields=replacement_fields,
        remove_fields={"dispatch_error", "order_id", "reason"},
    )
    if not target:
        raise HTTPException(409, "任务状态已变化，不能创建替换服务器")
    _record_admin_operation("public_task_redispatched", task=target, detail=f"更换云服务器 {old_instance_id or old_worker_id} -> {new_worker_id}")
    if _bus:
        _bus.publish({
            "type": "public_task_redispatched",
            "task_id": task_id,
            "old_worker_id": old_worker_id,
            "worker_id": new_worker_id,
        })

    created = {}
    try:
        created = client.run_worker_instance(
            task_id=task_id,
            worker_id=new_worker_id,
            program=_task_program(target),
        )
        new_cloud.update({
            **created,
            "provider": "aliyun",
            "created_at": time.time(),
            "release_on_success": True,
        })
        activated = repository.transition(
            task_id,
            expected_statuses={"provisioning"},
            status="worker_booting",
            fields={"cloud": new_cloud, "updated_at": time.time()},
        )
        if not activated:
            raise RuntimeError("任务状态已变化，新服务器不能激活")
        target = activated
        _record_admin_operation("cloud_instance_created", task=target, detail=f"重新派发创建 {created.get('instance_id') or ''}")
    except Exception as exc:  # noqa: BLE001
        created_instance_id = str(created.get("instance_id") or "")
        if created_instance_id:
            try:
                client.delete_instance(created_instance_id, force=True)
            except Exception as cleanup_exc:  # noqa: BLE001
                log.error(
                    "替换任务激活失败且回收新 ECS 失败: task=%s instance=%s error=%s",
                    task_id,
                    created_instance_id,
                    cleanup_exc,
                )
        new_cloud["provision_error"] = str(exc)
        new_cloud["provision_error_at"] = time.time()
        repository.transition(
            task_id,
            expected_statuses={"provisioning"},
            status="provision_failed",
            fields={"cloud": new_cloud, "updated_at": time.time()},
        )
        _record_admin_operation("cloud_instance_create_failed", task=target, detail=str(exc))
        raise HTTPException(500, f"重新派发创建阿里云 ECS 失败：{exc}") from exc

    _schedule_public_task_dispatch(task_id, new_worker_id, client.config.worker_boot_timeout)
    return {
        "status": "ok",
        "message": "新 ECS 已创建，正在等待 worker 连接 Redis，连接后会自动派发",
        "task": _decorate_public_tasks([target])[0],
    }


def _drop_public_task_job(task: dict) -> bool:
    if not _bus:
        return False
    return _bus.drop_job(str(task.get("worker_id") or ""), str(task.get("job_id") or ""))


def _remove_public_task_record(task_id: str) -> bool:
    return PublicTaskRepository(PUBLIC_TASKS_PATH).remove(task_id)


def _ensure_cloud_redis_firewall(client, target: dict, cloud: dict) -> None:
    """Fetch ECS public IP and allow that one IP to reach local Redis."""
    from .cloud import allow_redis_from_ip

    instance_id = str(cloud.get("instance_id") or "").strip()
    if not instance_id:
        return
    try:
        if not cloud.get("public_ip"):
            cloud.update(client.wait_instance_network(instance_id, timeout=90))
        task_id = str(target.get("task_id") or "")
        if task_id:
            latest = _find_public_task(task_id)
            if not _task_allows_cloud_activation(latest, str(target.get("worker_id") or "")):
                return
            latest_cloud = dict(latest.get("cloud") or {})
            if latest_cloud.get("instance_id") != instance_id:
                return
            latest_cloud.update(cloud)
            target = latest
            cloud = latest_cloud
        public_ip = str(cloud.get("public_ip") or "").strip()
        if public_ip and not cloud.get("redis_firewall_allowed_at"):
            cloud["redis_firewall"] = allow_redis_from_ip(public_ip, client.config.redis_port)
            cloud["redis_firewall_allowed_at"] = time.time()
        target["cloud"] = cloud
        _upsert_public_task(target)
    except Exception as exc:  # noqa: BLE001
        cloud["redis_firewall_error"] = str(exc)
        cloud["redis_firewall_error_at"] = time.time()
        target["cloud"] = cloud
        _upsert_public_task(target)


def _record_admin_operation(action: str, *, task: dict | None = None,
                            worker_id: str = "", label: str = "", detail: str = "",
                            owner_admin_id: int = 0) -> None:
    task = task or {}
    task_id = str(task.get("task_id") or "")
    worker_id = worker_id or str(task.get("worker_id") or "")
    label = label or str(task.get("label") or task_id or worker_id or action)
    owner_id = int(owner_admin_id or (_task_owner_id(task) if task else 0) or 0)
    if not owner_id and worker_id:
        matched_task = next(
            (
                item for item in _public_task_snapshot()
                if str(item.get("worker_id") or "") == worker_id
            ),
            None,
        )
        if matched_task:
            owner_id = _task_owner_id(matched_task)
        elif worker_id in _worker_configs:
            owner_id = int(
                _worker_configs[worker_id].owner_admin_id or _legacy_owner_id()
            )
    if _store:
        _operation_writer.submit({
            "action": action,
            "label": label,
            "task_id": task_id,
            "worker_id": worker_id,
            "detail": detail,
            "owner_admin_id": owner_id,
        })
    if _bus:
        _bus.publish({
            "type": "admin_operation",
            "action": action,
            "label": label,
            "task_id": task_id,
            "worker_id": worker_id,
            "detail": detail,
            "owner_admin_id": owner_id,
        })


def _record_admin_result(task: dict, reason: str, detail: str) -> None:
    job_id = str(task.get("job_id") or "")
    worker_id = str(task.get("worker_id") or "")
    if not job_id or not worker_id:
        return
    from .models import AttemptResult
    result = AttemptResult(
        job_id=job_id,
        task_id=str(task.get("label") or task.get("task_id") or ""),
        worker_id=worker_id,
        success=False,
        reason=reason,
        detail=detail,
    )
    if split_enabled() and _bus:
        # 人工终止与 Worker 回执经同一结果服务判重，防止覆盖已确认的订单。
        _bus.push_result(result)
        return
    if _store and not _store.record_result(result):
        if _bus:
            _bus.push_result(result)
        return
    if _bus:
        _bus.publish({
            "type": "job_result",
            "job_id": result.job_id,
            "task_id": result.task_id,
            "worker_id": result.worker_id,
            "success": result.success,
            "order_id": result.order_id,
            "reason": result.reason,
            "detail": result.detail,
        })


def public_submit_task(body: dict):
    """公开提交抢票任务。

    用户提交只进入待审核池；管理员审核后才创建一台云 ECS worker 并派发。
    """
    sess = _public_session(body.get("token", ""))
    project_id = int(body.get("project_id") or 0)
    screen_id = int(body.get("screen_id") or 0)
    sku_id = int(body.get("sku_id") or 0)
    if not project_id or not screen_id or not sku_id:
        raise HTTPException(400, "请选择完整的活动、场次和票档")
    xianyu_order_id = str(body.get("xianyu_order_id") or body.get("xianyu_order") or "").strip()
    if not xianyu_order_id:
        raise HTTPException(400, "请填写闲鱼订单号")
    ticket_meta = _validate_public_ticket_payload(body, project_id, screen_id, sku_id)
    normalized_for_signature = {
        **body,
        "id_bind": ticket_meta["id_bind"],
        "count": ticket_meta["count"],
        "sale_date": ticket_meta["sale_date"],
    }
    signature = _public_task_signature(sess["account_id"], normalized_for_signature, project_id, screen_id, sku_id)
    existing = _find_open_public_task(signature)
    if existing:
        if str(existing.get("xianyu_order_id") or "") == xianyu_order_id:
            return {
                "status": "ok", "created": False, "updated": False, "duplicate": True,
                "message": "相同配置的抢票申请已存在",
                "task": _decorate_public_tasks([existing])[0],
            }
        updated = _update_public_task_xianyu_order(existing, xianyu_order_id)
        if updated:
            _record_admin_operation(
                "public_task_order_updated",
                task=updated,
                detail=f"用户重新提交相同配置，闲鱼订单更新为 {xianyu_order_id}",
            )
            if _bus:
                _bus.publish({
                    "type": "public_task_order_updated",
                    "task_id": updated["task_id"],
                    "xianyu_order_id": xianyu_order_id,
                })
            return {
                "status": "ok", "created": False, "updated": True, "duplicate": True,
                "message": "已更新上一个抢票申请的闲鱼订单号",
                "task": _public_task_public_view(updated),
            }

    from .config import load_bhyg_settings
    bhyg_params = load_bhyg_settings()
    label = body.get("label") or f"用户任务 项目{project_id}"
    default_program = _default_ticket_program(ticket_meta["id_bind"])
    assign_body = {
        "account_id": sess["account_id"],
        "buyer_ids": body.get("buyer_ids", []),
        "project_id": project_id,
        "project_name": ticket_meta["project_name"],
        "screen_id": screen_id,
        "sku_id": sku_id,
        "pay_money": ticket_meta["pay_money"],
        "unit_price": ticket_meta["unit_price"],
        "deadline": ticket_meta["sale_start"],
        "screen_name": ticket_meta["screen_name"],
        "sku_desc": ticket_meta["sku_desc"],
        "label": label,
        "program": default_program,
        "action": body.get("action", "rush"),
        "id_bind": ticket_meta["id_bind"],
        "contact_name": body.get("contact_name", ""),
        "contact_tel": body.get("contact_tel", ""),
        "count": ticket_meta["count"],
        "enable_check_stock": False,
        "check_interval": float(body.get("check_interval", 3.0)),
        "retry_interval": float(bhyg_params["order_interval"]),
        "after_sale_begin_delay": float(bhyg_params["after_sale_begin_delay"]),
        "debug": bool(bhyg_params.get("debug", True)),
        "stock_check_available_delay": float(body.get("stock_check_available_delay", 0.0)),
        "delta": float(body.get("delta", 0.05)),
        "prefill_phone": body.get("prefill_phone", ""),
        "push_config": {"push_actions": []},
        "sale_date": ticket_meta["sale_date"],
        "max_per_order": ticket_meta["max_per_order"],
        "ticket_status": ticket_meta["ticket_status"],
        "hot_project": ticket_meta["hot_project"],
        "buyer_info": ticket_meta["buyer_info"],
        "advanced_mode": False,
    }
    buyer_snapshot = [] if assign_body["id_bind"] == 0 else _public_task_buyers_snapshot(sess["account_id"], assign_body.get("buyer_ids") or [])
    account_phone = str(sess.get("phone") or "").strip()
    public_task_id = f"utask-{int(time.time() * 1000)}-{secrets.token_hex(3)}"
    record = {
        "task_id": public_task_id,
        "job_id": "",
        "worker_id": "",
        "account_id": sess["account_id"],
        "uid": sess.get("uid"),
        "username": sess.get("username", ""),
        "owner_admin_id": int(sess.get("owner_admin_id") or _legacy_owner_id()),
        "project_id": project_id,
        "screen_id": screen_id,
        "sku_id": sku_id,
        "screen_name": assign_body["screen_name"],
        "sku_desc": assign_body["sku_desc"],
        "label": label,
        "program": default_program,
        "signature": signature,
        "status": "pending_review",
        "created_at": time.time(),
        "assign_body": assign_body,
        "buyer_ids": list(assign_body.get("buyer_ids") or []),
        "pay_money": assign_body["pay_money"],
        "unit_price": assign_body["unit_price"],
        "deadline": assign_body["deadline"],
        "action": assign_body["action"],
        "id_bind": assign_body["id_bind"],
        "contact_name": assign_body["contact_name"],
        "contact_tel": assign_body["contact_tel"],
        "count": assign_body["count"],
        "prefill_phone": assign_body["prefill_phone"],
        "account_phone": account_phone,
        "query_phone": account_phone,
        "xianyu_order_id": xianyu_order_id,
        "sale_date": assign_body["sale_date"],
        "max_per_order": assign_body["max_per_order"],
        "ticket_status": assign_body["ticket_status"],
        "hot_project": assign_body["hot_project"],
        "buyer_info": assign_body["buyer_info"],
        "advanced_mode": assign_body["advanced_mode"],
        "buyer_snapshot": buyer_snapshot,
        "push_config": assign_body["push_config"],
        "check_interval": assign_body["check_interval"],
        "stock_check_available_delay": assign_body["stock_check_available_delay"],
        "delta": assign_body["delta"],
        "params": {
            "order_interval": assign_body["retry_interval"],
            "after_sale_begin_delay": assign_body["after_sale_begin_delay"],
            "debug": assign_body["debug"],
        },
    }
    _upsert_public_task(record)
    _record_admin_operation("public_task_submitted", task=record, detail=f"用户提交申请，闲鱼订单 {xianyu_order_id}")
    if _bus:
        _bus.publish({"type": "public_task_submitted", **record})
    return {"status": "ok", "created": True, "updated": False, "message": "申请已提交，等待审核", "task": record}


def _public_task_worker_snapshot(tasks: list[dict], *, cached: bool = False) -> dict[str, dict]:
    """只读取这些公开任务所需的心跳，避免调用管理端 worker 全量聚合。"""
    worker_ids = {
        str(task.get("worker_id") or "")
        for task in tasks
        if task.get("worker_id")
    }
    if not worker_ids:
        return {}
    if split_enabled():
        # 网站、日志和云进程都可能读取声明，账号归属变更后不能沿用旧副本。
        global _worker_config_stamp
        try:
            stat = os.stat(SETTINGS_PATH)
            stamp = (stat.st_ino, stat.st_mtime_ns)
        except FileNotFoundError:
            stamp = ()
        if stamp != _worker_config_stamp:
            _reload_worker_configs()
            _worker_config_stamp = stamp
    # 只合并页面对同一组节点的读取。审批、派发、释放等操作必须拿最新心跳。
    if cached:
        heartbeats = _heartbeat_snapshots.get(
            ("task_heartbeats", id(_bus), frozenset(worker_ids)),
            lambda: worker_heartbeats(_bus, worker_ids),
            ttl=0.5,
        )
    else:
        heartbeats = worker_heartbeats(_bus, worker_ids)
    # CPP 云 Worker 由 CPP 专用控制台和数据库管理，绝不投影进 B 站 Worker 列表。
    live = {
        worker_id: worker
        for worker_id, worker in heartbeats.items()
        if str((worker or {}).get("program") or "").lower() != "cppticket"
        and not str(worker_id).startswith("cpp-cloud-")
    }
    workers: dict[str, dict] = {}
    for worker_id in worker_ids:
        if worker_id in _deleted_workers:
            continue
        config = _worker_configs.get(worker_id)
        if config:
            workers[worker_id] = {
                "worker_id": worker_id,
                "status": "offline",
                "busy_slots": 0,
                "max_slots": config.max_slots,
                "program": config.program,
                "public_ip": config.public_ip,
                "owner_admin_id": int(
                    config.owner_admin_id or _legacy_owner_id()
                ),
            }
        if worker_id in live:
            current = _worker_heartbeat_view(live[worker_id])
            workers.setdefault(worker_id, {"public_ip": ""})
            workers[worker_id].update(current)
    return workers


def _decorate_public_tasks(tasks: list[dict], *, cached_heartbeats: bool = False) -> list[dict]:
    from .booking_demand import booking_demand_key

    results = {}
    if _store:
        recent_results = _read_cache.get(
            ("recent_task_results", id(_store), 500),
            lambda: _store.get_recent_results(500),
            ttl=READ_CACHE_TTL_SECONDS,
        )
        for result in recent_results:
            results[result.get("job_id")] = result
    workers_by_id = _public_task_worker_snapshot(tasks, cached=cached_heartbeats)
    out = []
    for task in tasks:
        item = dict(task)
        item["demand_key"] = booking_demand_key(task)
        item["program"] = _task_program(item)
        result = results.get(task.get("job_id"))
        worker = workers_by_id.get(task.get("worker_id"))
        if worker:
            item["worker"] = worker
        if task.get("worker_id") and (
            not worker or worker.get("status") == "offline"
        ):
            item["worker_missing"] = True

        persisted_status = str(item.get("status") or "queued")
        cloud = item.get("cloud") or {}
        if cloud.get("provision_error") and not item.get("provision_error"):
            item["provision_error"] = cloud["provision_error"]
        release_reason = str(cloud.get("release_reason") or "")
        if result and result.get("success"):
            item["result"] = result
            item["status"] = "success"
            item["order_id"] = result.get("order_id") or item.get("order_id", "")
            item["reason"] = "ok"
        elif persisted_status == "success":
            item["status"] = "success"
            item["order_id"] = item.get("order_id", "")
        elif persisted_status in ("terminated", "rejected"):
            item["status"] = persisted_status
            item["reason"] = item.get("reason", "worker_deleted")
        elif cloud.get("released_at") and (
            release_reason or item.get("terminated_at")
        ):
            # A released instance is terminal. Ignore delayed pause/failure
            # results left in Redis by an older API process.
            if release_reason == "job_success":
                item["status"] = "success"
                item["reason"] = "ok"
            else:
                item["status"] = "terminated"
                item["reason"] = (
                    "manual_cloud_release"
                    if release_reason == "manual"
                    else release_reason or "cloud_released"
                )
        elif persisted_status in ("stopped", "stop_requested"):
            # 管理员操作意图优先于尚未来得及更新的旧心跳，避免暂停后先变回“运行中”。
            item["status"] = persisted_status
        elif result:
            item["result"] = result
            reason = str(result.get("reason") or "")
            if reason in ("manual_pause", "manual_worker_stop"):
                item["status"] = "stopped"
            elif reason == "manual_cloud_release":
                item["status"] = "terminated"
            elif reason == "cancelled":
                item["status"] = "cancelled"
            else:
                item["status"] = "failed"
            item["order_id"] = result.get("order_id", "")
            item["reason"] = reason
        elif (
            worker
            and worker.get("status") != "offline"
            and str(worker.get("current_job_id") or "") == str(task.get("job_id") or "")
            and task.get("job_id")
        ):
            if worker.get("paused") or worker.get("status") == "paused":
                item["status"] = "stopped"
            else:
                item["status"] = "running"
        elif persisted_status in REVIEW_PUBLIC_TASK_STATUSES | ACTIVE_PUBLIC_TASK_STATUSES:
            item["status"] = persisted_status
        elif persisted_status not in ("cancelled", "failed"):
            item["status"] = "queued"
        out.append(item)
    return out


def public_my_tasks(body: dict):
    sess = _public_session(body.get("token", ""))
    tasks = PublicTaskRepository(PUBLIC_TASKS_PATH).account_tasks(
        sess["account_id"]
    )
    return {"tasks": _decorate_public_tasks(tasks, cached_heartbeats=True)}


def public_query_task(body: dict):
    phone = str(body.get("phone") or "").strip()
    token = str(body.get("token") or "").strip()
    if token:
        session = _public_session(token)
        matches = PublicTaskRepository(PUBLIC_TASKS_PATH).account_tasks(session["account_id"])
        matches = [task for task in matches if task.get("status") not in TERMINAL_PUBLIC_TASK_STATUSES]
        matches.sort(key=lambda item: item.get("updated_at") or item.get("created_at") or 0, reverse=True)
        return {"tasks": [_public_task_public_view(t) for t in _decorate_public_tasks(matches[:10])]}
    if not (phone.isdigit() and len(phone) == 11):
        raise HTTPException(400, "请输入 11 位完整手机号")
    if postgres_enabled():
        matches = PublicTaskRepository(PUBLIC_TASKS_PATH).query_phone(
            phone,
            TERMINAL_PUBLIC_TASK_STATUSES,
            limit=10,
        )
    else:
        matches = [
            task
            for task in _public_task_snapshot()
            if task.get("status") not in TERMINAL_PUBLIC_TASK_STATUSES
            and _public_task_matches_phone(task, phone)
        ]
        matches.sort(
            key=lambda item: item.get("updated_at") or item.get("created_at") or 0,
            reverse=True,
        )
        matches = matches[:10]
    matches = [task for task in matches if _public_task_matches_phone(task, phone)]
    decorated = _decorate_public_tasks(matches)
    return {"tasks": [_public_task_public_view(t) for t in decorated]}


def public_update_task(body: dict, request: Request = None):
    owner = _public_authorization(body, request)
    token = str(body.get("token") or "").strip()
    phone = str(body.get("phone") or "").strip()
    task_id = str(body.get("task_id") or "").strip()
    if not token and not (phone.isdigit() and len(phone) == 11):
        raise HTTPException(400, "请输入 11 位完整手机号")
    if not task_id:
        raise HTTPException(400, "缺少 task_id")
    target = _find_public_task(task_id)
    if _public_task_account_owner_id(target) != int(owner["id"]):
        raise HTTPException(404, "抢票申请不存在")
    if token:
        session = _public_session(token)
        if _canonical_account_id(str(target.get("account_id") or "")) != _canonical_account_id(session["account_id"]):
            raise HTTPException(404, "抢票申请不存在")
    if target.get("status") in TERMINAL_PUBLIC_TASK_STATUSES:
        raise HTTPException(409, "该抢票申请已终止，请重新提交")
    if not token and not _public_task_matches_phone(target, phone):
        raise HTTPException(403, "手机号与抢票申请不匹配")
    xianyu_order_id = str(body.get("xianyu_order_id") or target.get("xianyu_order_id") or "").strip()
    if not xianyu_order_id:
        raise HTTPException(400, "请填写闲鱼订单号")
    assign_body = _public_task_payload_to_assign_body(target, body)
    _validate_task_program_compatibility(
        {**target, "id_bind": assign_body["id_bind"]},
        _normalize_ticket_program(assign_body.get("program")),
    )
    buyer_snapshot = [] if assign_body["id_bind"] == 0 else _public_task_buyers_snapshot(target.get("account_id", ""), assign_body.get("buyer_ids") or [])
    if token:
        phone = str(target.get("query_phone") or "").strip()
    account_phone = _public_task_account_phone(target) or phone
    signature = _public_task_signature(
        target.get("account_id", ""),
        {**body, **assign_body},
        int(assign_body["project_id"]),
        int(assign_body["screen_id"]),
        int(assign_body["sku_id"]),
    )
    worker_id = target.get("worker_id", "")
    if not worker_id:
        updated = {
            **target,
            "project_id": assign_body["project_id"],
            "screen_id": assign_body["screen_id"],
            "sku_id": assign_body["sku_id"],
            "screen_name": assign_body.get("screen_name", ""),
            "sku_desc": assign_body.get("sku_desc", ""),
            "label": assign_body.get("label", target.get("label", "")),
            "signature": signature,
            "updated_at": time.time(),
            "updated_by_phone": phone,
            "assign_body": assign_body,
            "buyer_ids": list(assign_body.get("buyer_ids") or []),
            "buyer_snapshot": buyer_snapshot,
            "account_phone": account_phone,
            "query_phone": account_phone,
            "pay_money": assign_body["pay_money"],
            "unit_price": assign_body.get("unit_price", 0),
            "deadline": assign_body.get("deadline", ""),
            "action": assign_body.get("action", "rush"),
            "id_bind": assign_body["id_bind"],
            "contact_name": assign_body.get("contact_name", ""),
            "contact_tel": assign_body.get("contact_tel", ""),
            "count": assign_body["count"],
            "prefill_phone": assign_body.get("prefill_phone", ""),
            "push_config": assign_body.get("push_config") or {"push_actions": []},
            "check_interval": assign_body.get("check_interval", 3.0),
            "stock_check_available_delay": assign_body.get("stock_check_available_delay", 0.0),
            "delta": assign_body.get("delta", 0.05),
            "xianyu_order_id": xianyu_order_id,
            "sale_date": assign_body.get("sale_date", ""),
            "max_per_order": assign_body.get("max_per_order", 1),
            "ticket_status": assign_body.get("ticket_status", ""),
            "hot_project": bool(assign_body.get("hot_project", False)),
            "buyer_info": assign_body.get("buyer_info", ""),
            "params": {
                "order_interval": assign_body["retry_interval"],
                "after_sale_begin_delay": assign_body["after_sale_begin_delay"],
                "debug": assign_body["debug"],
            },
        }
        _upsert_public_task(updated)
        _record_admin_operation("public_task_updated", task=updated, detail="用户更新待审核申请")
        if _bus:
            _bus.publish({"type": "public_task_updated", "task_id": task_id, "pending_review": True})
        return {"status": "ok", "message": "申请已更新，等待审核", "task": _public_task_public_view(updated)}
    worker = _public_task_worker_snapshot([target]).get(worker_id)
    if not worker or worker.get("status") == "offline":
        target["status"] = "terminated"
        target["reason"] = "worker_deleted"
        target["terminated_at"] = time.time()
        _upsert_public_task(target)
        raise HTTPException(409, "该任务的 worker 已删除，任务已终止")

    old_job_id = target.get("job_id", "")
    dropped = _drop_public_task_job(target)
    from .models import ControlSignal
    if _bus:
        _bus.push_signal(ControlSignal(
            signal="cancel",
            worker_id=worker_id,
            job_id=old_job_id,
            reason="task_replaced",
            detail="用户更新配置后替换旧抢票任务",
        ))
        if worker.get("paused") or worker.get("status") == "paused":
            _bus.push_signal(ControlSignal(signal="resume", worker_id=worker_id))
        _bus.publish({
            "type": "public_task_update_requested",
            "task_id": task_id,
            "worker_id": worker_id,
            "old_job_id": old_job_id,
            "dropped_queued_job": dropped,
        })

    assigned = assign_worker(worker_id, assign_body)
    updated = {
        **target,
        "job_id": assigned["job_id"],
        "project_id": assign_body["project_id"],
        "screen_id": assign_body["screen_id"],
        "sku_id": assign_body["sku_id"],
        "screen_name": assign_body.get("screen_name", ""),
        "sku_desc": assign_body.get("sku_desc", ""),
        "label": assign_body.get("label", target.get("label", "")),
        "signature": signature,
        "status": "queued",
        "updated_at": time.time(),
        "updated_by_phone": phone,
        "assign_body": assign_body,
        "buyer_ids": list(assign_body.get("buyer_ids") or []),
        "buyer_snapshot": buyer_snapshot,
        "account_phone": account_phone,
        "query_phone": account_phone,
        "pay_money": assign_body["pay_money"],
        "unit_price": assign_body.get("unit_price", 0),
        "deadline": assign_body.get("deadline", ""),
        "action": assign_body.get("action", "rush"),
        "id_bind": assign_body["id_bind"],
        "contact_name": assign_body.get("contact_name", ""),
        "contact_tel": assign_body.get("contact_tel", ""),
        "count": assign_body["count"],
        "prefill_phone": assign_body.get("prefill_phone", ""),
        "push_config": assign_body.get("push_config") or {"push_actions": []},
        "check_interval": assign_body.get("check_interval", 3.0),
        "stock_check_available_delay": assign_body.get("stock_check_available_delay", 0.0),
        "delta": assign_body.get("delta", 0.05),
        "xianyu_order_id": xianyu_order_id,
        "sale_date": assign_body.get("sale_date", ""),
        "max_per_order": assign_body.get("max_per_order", 1),
        "ticket_status": assign_body.get("ticket_status", ""),
        "hot_project": bool(assign_body.get("hot_project", False)),
        "buyer_info": assign_body.get("buyer_info", ""),
            "params": {
                "order_interval": assign_body["retry_interval"],
                "after_sale_begin_delay": assign_body["after_sale_begin_delay"],
                "debug": assign_body["debug"],
            },
        }
    updated.pop("paused_job_id", None)
    _upsert_public_task(updated)
    _record_admin_operation("public_task_updated", task=updated, detail=f"用户更新已派发申请，替换旧 job {old_job_id}")
    if _bus:
        _bus.publish({
            "type": "public_task_updated",
            "task_id": task_id,
            "worker_id": worker_id,
            "old_job_id": old_job_id,
            "job_id": assigned["job_id"],
        })
    return {"status": "ok", "message": "上号成功！", "task": _public_task_public_view(updated)}


@app.post("/public/tasks/submit")
async def public_submit_task_route(body: dict):
    return await _run_public_state(public_submit_task, body)


@app.post("/public/tasks")
async def public_my_tasks_route(body: dict):
    return await _run_public_state(public_my_tasks, body)


@app.post("/public/tasks/query")
async def public_query_task_route(body: dict):
    return await _run_public_state(public_query_task, body)


@app.post("/public/tasks/update")
async def public_update_task_route(body: dict, request: Request = None):
    return await _run_public_state(public_update_task, body, request)


@app.get("/admin/public-tasks")
def admin_public_tasks(request: Request = None, limit: int = MAX_PUBLIC_TASKS):
    user = _request_admin(request)
    requested_limit = int(limit or MAX_PUBLIC_TASKS)
    # 旧管理端包会常驻轮询 limit=100；发布后无需等待用户刷新页面即可补回卡片。
    if requested_limit == 100:
        requested_limit = MAX_PUBLIC_TASKS
    limit = max(1, min(requested_limit, MAX_PUBLIC_TASKS))
    keep_statuses = ACTIVE_PUBLIC_TASK_STATUSES | {"success"}
    if postgres_enabled():
        tasks = PublicTaskRepository(PUBLIC_TASKS_PATH).list_tasks(
            statuses=keep_statuses,
            owner_ids=_visible_owner_ids_for(user),
            limit=limit * 3,
            newest_first=True,
        )
    else:
        tasks = [
            t for t in _public_task_snapshot()
            if t.get("status", "queued") in keep_statuses and _visible_task(t, user)
        ][-(limit * 3):]
        tasks.reverse()
    decorated = _decorate_public_tasks(tasks, cached_heartbeats=True)
    visible = [t for t in decorated if t.get("status", "queued") in keep_statuses]
    return {"tasks": _decorate_owners(visible[:limit], user)}


@app.get("/admin/archived-public-successes")
def admin_archived_public_successes(request: Request):
    """只读卡片补充接口，不改变运行表或实时实例接口的返回内容。"""
    user = _request_admin(request)
    if not _store:
        return {"tasks": []}

    def load():
        runtime_ids = PublicTaskRepository(PUBLIC_TASKS_PATH).task_ids()
        cards = _store.get_archived_success_cards(_visible_owner_ids_for(user), runtime_ids, limit=MAX_PUBLIC_TASKS)
        return {"tasks": _scope_history_rows(cards, user)}

    return _read_cache.get(("archived_public_successes", id(_store), _read_scope_key(user)), load, ttl=90)


@app.post("/admin/public-tasks/manual")
def admin_create_public_task(body: dict, request: Request):
    """管理端手动创建一条待审核抢票申请。

    仍然走 public task 审核/云 worker 派发链路：创建后需要点击“通过并创建云服务器”。
    """
    from .config import load_account, load_bhyg_settings

    account_id = _canonical_account_id(str(body.get("account_id") or "").strip())
    acc = load_account(account_id)
    if not acc:
        raise HTTPException(404, f"账号 {account_id} 不存在")
    user = require_account_access(request, account_id)
    if not _cookie_text(acc.cookie or {}):
        raise HTTPException(400, "账号 Cookie 不完整，请先在账号管理里重新登录")

    project_id = _safe_int(body.get("project_id"), 0)
    screen_id = _safe_int(body.get("screen_id"), 0)
    sku_id = _safe_int(body.get("sku_id"), 0)
    if not project_id or not screen_id or not sku_id:
        raise HTTPException(400, "请选择完整的活动、场次和票档")
    xianyu_order_id = str(body.get("xianyu_order_id") or body.get("xianyu_order") or "").strip()
    if not xianyu_order_id:
        raise HTTPException(400, "请填写闲鱼订单号")

    ticket_meta = _validate_public_ticket_payload(body, project_id, screen_id, sku_id, account_id=account_id)
    normalized_for_signature = {
        **body,
        "id_bind": ticket_meta["id_bind"],
        "count": ticket_meta["count"],
        "sale_date": ticket_meta["sale_date"],
    }
    signature = _public_task_signature(account_id, normalized_for_signature, project_id, screen_id, sku_id)
    existing = _find_active_public_task(signature)
    if existing:
        return {"status": "ok", "duplicate": True, "message": "已存在相同的未结束申请", "task": _decorate_public_tasks([existing])[0]}

    buyer_ids = [] if ticket_meta["id_bind"] == 0 else [int(x) for x in (body.get("buyer_ids") or []) if str(x).isdigit()]
    buyer_snapshot = [] if ticket_meta["id_bind"] == 0 else _public_task_buyers_snapshot(account_id, buyer_ids)
    if ticket_meta["id_bind"] != 0 and len(buyer_snapshot) != len(set(buyer_ids)):
        raise HTTPException(400, "选择的购买人不属于该账号，请刷新账号后重试")

    bhyg_params = load_bhyg_settings()
    label = str(body.get("label") or "").strip() or " ".join([
        str(ticket_meta.get("project_name") or f"项目{project_id}"),
        str(ticket_meta.get("sale_date") or ""),
        str(ticket_meta.get("screen_name") or ""),
        str(ticket_meta.get("sku_desc") or ""),
    ]).strip()
    default_program = _default_ticket_program(ticket_meta["id_bind"])
    assign_body = {
        "account_id": account_id,
        "buyer_ids": buyer_ids,
        "project_id": project_id,
        "project_name": ticket_meta["project_name"],
        "screen_id": screen_id,
        "sku_id": sku_id,
        "pay_money": ticket_meta["pay_money"],
        "unit_price": ticket_meta["unit_price"],
        "deadline": ticket_meta["sale_start"],
        "screen_name": ticket_meta["screen_name"],
        "sku_desc": ticket_meta["sku_desc"],
        "label": label,
        "program": default_program,
        "action": body.get("action", "rush"),
        "id_bind": ticket_meta["id_bind"],
        "contact_name": str(body.get("contact_name") or "").strip(),
        "contact_tel": str(body.get("contact_tel") or "").strip(),
        "count": ticket_meta["count"],
        "enable_check_stock": False,
        "check_interval": float(body.get("check_interval", 3.0)),
        "retry_interval": float(bhyg_params["order_interval"]),
        "after_sale_begin_delay": float(bhyg_params["after_sale_begin_delay"]),
        "debug": bool(bhyg_params.get("debug", True)),
        "stock_check_available_delay": float(body.get("stock_check_available_delay", 0.0)),
        "delta": float(body.get("delta", 0.05)),
        "prefill_phone": str(body.get("prefill_phone") or "").strip(),
        "push_config": {"push_actions": []},
        "sale_date": ticket_meta["sale_date"],
        "max_per_order": ticket_meta["max_per_order"],
        "ticket_status": ticket_meta["ticket_status"],
        "hot_project": ticket_meta["hot_project"],
        "buyer_info": ticket_meta["buyer_info"],
        "advanced_mode": False,
    }
    account_phone = str(acc.phone or "").strip()
    public_task_id = f"utask-{int(time.time() * 1000)}-{secrets.token_hex(3)}"
    record = {
        "task_id": public_task_id,
        "job_id": "",
        "worker_id": "",
        "account_id": account_id,
        "uid": acc.uid,
        "username": acc.username,
        "project_id": project_id,
        "screen_id": screen_id,
        "sku_id": sku_id,
        "screen_name": assign_body["screen_name"],
        "sku_desc": assign_body["sku_desc"],
        "label": label,
        "program": default_program,
        "signature": signature,
        "status": "pending_review",
        "source": "admin_manual",
        "owner_admin_id": int(acc.owner_admin_id or user["id"]),
        "created_at": time.time(),
        "assign_body": assign_body,
        "buyer_ids": buyer_ids,
        "pay_money": assign_body["pay_money"],
        "unit_price": assign_body["unit_price"],
        "deadline": assign_body["deadline"],
        "action": assign_body["action"],
        "id_bind": assign_body["id_bind"],
        "contact_name": assign_body["contact_name"],
        "contact_tel": assign_body["contact_tel"],
        "count": assign_body["count"],
        "prefill_phone": assign_body["prefill_phone"],
        "account_phone": account_phone,
        "query_phone": account_phone,
        "xianyu_order_id": xianyu_order_id,
        "sale_date": assign_body["sale_date"],
        "max_per_order": assign_body["max_per_order"],
        "ticket_status": assign_body["ticket_status"],
        "hot_project": assign_body["hot_project"],
        "buyer_info": assign_body["buyer_info"],
        "advanced_mode": assign_body["advanced_mode"],
        "buyer_snapshot": buyer_snapshot,
        "push_config": assign_body["push_config"],
        "check_interval": assign_body["check_interval"],
        "stock_check_available_delay": assign_body["stock_check_available_delay"],
        "delta": assign_body["delta"],
        "params": {
            "order_interval": assign_body["retry_interval"],
            "after_sale_begin_delay": assign_body["after_sale_begin_delay"],
            "debug": assign_body["debug"],
        },
    }
    _upsert_public_task(record)
    _record_admin_operation("manual_task_created", task=record, detail=f"手动创建待审核申请，闲鱼订单 {xianyu_order_id}")
    if _bus:
        _bus.publish({"type": "public_task_submitted", **record})
    return {"status": "ok", "message": "手动申请已创建，等待审核", "task": _decorate_public_tasks([record])[0]}


@app.post("/admin/public-tasks/{task_id}/restore")
def admin_restore_public_task(task_id: str, request: Request = None):
    """从终止历史复制一条待审核申请，保留原始票务资料。"""
    user = _request_admin(request)
    source = PublicTaskRepository(PUBLIC_TASKS_PATH).find_task(task_id)
    if not source:
        raise HTTPException(404, "历史抢票申请不存在")
    if not _can_access_owner(user, _task_owner_id(source)):
        raise HTTPException(403, "无权恢复该申请")
    now = time.time()
    restored = dict(source)
    restored_id = f"utask-restore-{int(now * 1000)}-{secrets.token_hex(3)}"
    restored.update({
        "task_id": restored_id,
        "job_id": "",
        "worker_id": "",
        "status": "pending_review",
        "source": "admin_restore",
        "created_at": now,
        "updated_at": now,
    })
    for field in ("cloud", "approved_at", "dispatched_at", "terminated_at", "reason", "result", "order_id"):
        restored.pop(field, None)
    _upsert_public_task(restored)
    archive = getattr(_store, "record_application", None) if _store else None
    if callable(archive):
        archive(restored)
    _record_admin_operation("public_task_restored", task=restored, detail=f"从历史申请 {task_id} 恢复为待审核")
    return {"status": "ok", "message": "历史申请已恢复为待审核", "task": _decorate_public_tasks([restored])[0]}


def _apply_public_task_program(target: dict, program: object) -> dict:
    normalized = _normalize_ticket_program(program)
    if target.get("job_id") or (target.get("cloud") or {}).get("instance_id"):
        raise HTTPException(409, "服务器已创建或任务已派发，不能再切换抢票工具")
    _validate_task_program_compatibility(target, normalized)
    assign_body = _public_task_assign_body(target)
    assign_body["program"] = normalized
    target["program"] = normalized
    target["assign_body"] = assign_body
    target["updated_at"] = time.time()
    return target


def _set_public_task_program(target: dict, program: object) -> dict:
    _apply_public_task_program(target, program)
    _upsert_public_task(target)
    return target


@app.post("/admin/public-tasks/{task_id}/program")
def admin_set_public_task_program(task_id: str, body: dict, request: Request = None):
    """为尚未创建服务器的申请选择唯一 Driver；运行中禁止切换。"""
    target = _find_public_task(task_id)
    _require_task_access(request, target)
    if target.get("status") in TERMINAL_PUBLIC_TASK_STATUSES:
        raise HTTPException(409, "该任务已终止，不能切换抢票工具")
    _set_public_task_program(target, body.get("program"))
    _record_admin_operation(
        "public_task_program_selected",
        task=target,
        detail=f"服务器抢票工具设为 {target['program']}",
    )
    if _bus:
        _bus.publish({
            "type": "public_task_program_selected",
            "task_id": task_id,
            "program": target["program"],
        })
    return {"status": "ok", "task": _decorate_public_tasks([target])[0]}


def admin_approve_public_task(task_id: str, request: Request = None, body: dict | None = None):
    """审核通过：只写入持久化创建队列，不在 API 进程调用云厂商。"""
    target = _find_public_task(task_id)
    _require_task_access(request, target)
    if target.get("status") in TERMINAL_PUBLIC_TASK_STATUSES:
        raise HTTPException(409, "该任务已终止，不能审核")
    if target.get("job_id"):
        return {"status": "ok", "message": "该任务已派发", "task": _decorate_public_tasks([target])[0]}
    if target.get("status") in {"provision_queued", "provisioning", "worker_booting", "dispatching"}:
        cloud = target.get("cloud") or {}
        worker_id = str(target.get("worker_id") or "")
        if not split_enabled() and cloud.get("instance_id") and worker_id:
            from .cloud import AliyunConfig

            _schedule_public_task_dispatch(
                task_id,
                worker_id,
                AliyunConfig.from_env().worker_boot_timeout,
            )
        return {
            "status": "ok",
            "message": "云服务器已在创建或启动中，请勿重复提交",
            "task": _decorate_public_tasks([target])[0],
        }
    requested_program = (body or {}).get("program")
    if requested_program:
        _apply_public_task_program(target, requested_program)
    program = _task_program(target)
    _validate_task_program_compatibility(target, program)

    worker_id = target.get("worker_id") or _cloud_worker_id(task_id)
    cloud = target.get("cloud") or {}
    cloud["program"] = program
    approved_at = time.time()
    claim_fields = {
        "worker_id": worker_id,
        "approved_at": approved_at,
        "updated_at": approved_at,
        "cloud": cloud,
        "program": program,
    }
    if isinstance(target.get("assign_body"), dict):
        claim_fields["assign_body"] = target["assign_body"]
    repository = PublicTaskRepository(PUBLIC_TASKS_PATH)
    claimed = repository.transition(
        task_id,
        expected_statuses={
            "pending_review",
            "submitted",
            "approved",
            "provision_failed",
            "dispatch_failed",
        },
        status="provision_queued",
        fields=claim_fields,
    )
    if not claimed:
        latest = repository.find_task(task_id) or target
        latest_cloud = latest.get("cloud") or {}
        latest_worker_id = str(latest.get("worker_id") or "")
        if not split_enabled() and latest_cloud.get("instance_id") and latest_worker_id:
            from .cloud import AliyunConfig

            _schedule_public_task_dispatch(
                task_id,
                latest_worker_id,
                AliyunConfig.from_env().worker_boot_timeout,
            )
        return {
            "status": "ok",
            "message": "云服务器已在创建或启动中，请勿重复提交",
            "task": _decorate_public_tasks([latest])[0],
        }
    target = claimed
    queued_at = time.time()
    target = repository.transition(
        task_id,
        expected_statuses={"provision_queued"},
        status="provision_queued",
        fields={"provision_queued_at": queued_at, "updated_at": queued_at},
    ) or target
    _record_admin_operation("public_task_approved", task=target, detail="审核通过并进入云服务器创建队列")
    if _bus:
        _bus.publish({"type": "public_task_approved", "task_id": task_id, "worker_id": worker_id})
    return {
        "status": "accepted",
        "message": "审批已受理，任务已进入独立的云服务器创建队列",
        "task": _decorate_public_tasks([target])[0],
    }


@app.post(
    "/admin/public-tasks/{task_id}/approve",
    name="admin_approve_public_task",
    status_code=202,
)
async def _admin_approve_public_task_route(
    task_id: str,
    request: Request = None,
    body: dict | None = None,
):
    """快速写入持久化队列；云创建由独立 provisioner 服务执行。"""
    return await _run_public_state(admin_approve_public_task, task_id, request, body)


@app.post("/admin/public-tasks/{task_id}/dispatch")
def admin_dispatch_public_task(task_id: str, request: Request = None):
    """重新派发：保留申请信息，更换一台云服务器后继续抢票。"""
    target = _find_public_task(task_id)
    _require_task_access(request, target)
    if target.get("status") in TERMINAL_PUBLIC_TASK_STATUSES or target.get("status") == "success":
        raise HTTPException(409, "该任务已结束，不能重新派发")
    return _replace_public_task_cloud_server(target)


@app.post("/admin/public-tasks/approve-all")
def admin_approve_all_public_tasks(request: Request = None):
    """批量通过待审核申请并启动云服务器创建流程，不等待 worker 启动。"""
    candidates = [
        task for task in _public_task_snapshot()
        if _visible_task(task, _request_admin(request))
        and not task.get("job_id")
        and task.get("status", "pending_review") in {"pending_review", "submitted", "provision_failed"}
    ]
    if not candidates:
        return {"status": "ok", "approved": 0, "created": 0, "failed": 0, "tasks": []}

    approved = created_count = failed = 0
    changed = []
    for target in candidates:
        task_id = str(target.get("task_id") or "")
        before_instance = str((target.get("cloud") or {}).get("instance_id") or "")
        try:
            if request is None:
                admin_approve_public_task(task_id)
            else:
                admin_approve_public_task(task_id, request)
            approved += 1
        except HTTPException:
            failed += 1
        latest = PublicTaskRepository(PUBLIC_TASKS_PATH).find_task(task_id)
        if not latest:
            continue
        after_instance = str((latest.get("cloud") or {}).get("instance_id") or "")
        if after_instance and after_instance != before_instance:
            created_count += 1
        changed.append(latest)
    if _bus:
        _bus.publish({"type": "public_tasks_approved_all", "approved": approved, "created": created_count, "failed": failed})
    return {"status": "ok", "approved": approved, "created": created_count, "failed": failed, "tasks": _decorate_public_tasks(changed)}


@app.post("/admin/public-tasks/{task_id}/reject")
def admin_reject_public_task(task_id: str, request: Request = None, body: dict | None = None):
    target = _find_public_task(task_id)
    _require_task_access(request, target)
    if target.get("job_id"):
        raise HTTPException(409, "该任务已经派发，不能直接拒绝，请先停止/释放")
    if target.get("status") in TERMINAL_PUBLIC_TASK_STATUSES:
        raise HTTPException(409, "该任务已终止")
    target["status"] = "rejected"
    target["reject_reason"] = (body or {}).get("reason", "")
    target["rejected_at"] = time.time()
    _upsert_public_task(target)
    _record_admin_operation("public_task_rejected", task=target, detail=target["reject_reason"])
    if _bus:
        _bus.publish({"type": "public_task_rejected", "task_id": task_id})
    return {"status": "ok", "task": target}


def _schedule_cloud_instance_stop(
    task_id: str,
    instance_id: str,
    *,
    timeout: float = 180.0,
) -> None:
    """等待 ECS 进入已停止状态，并清理可能变化的公网 IP 防火墙规则。"""
    if not task_id or not instance_id:
        return

    def _runner() -> None:
        from .cloud import AliyunEcsClient, delete_redis_firewall_for_ip

        client = AliyunEcsClient()
        try:
            state = client.wait_instance_status(
                instance_id,
                {"Stopped"},
                timeout=timeout,
            )
            target = _find_public_task(task_id)
            cloud = dict(target.get("cloud") or {})
            if cloud.get("instance_id") != instance_id or cloud.get("released_at"):
                return
            instance_status = str(state.get("instance_status") or "")
            if instance_status.lower() != "stopped":
                message = f"等待 ECS 停止超时，当前状态：{instance_status or '未知'}"
                cloud.update({
                    "instance_state": instance_status or "unknown",
                    "power_error": message,
                    "power_error_at": time.time(),
                })
                target["status"] = "instance_stop_failed"
                target["cloud"] = cloud
                target["updated_at"] = time.time()
                _upsert_public_task(target)
                return

            previous_public_ip = str(cloud.get("public_ip") or "")
            if previous_public_ip and cloud.get("redis_firewall_allowed_at"):
                cloud["redis_firewall_delete"] = delete_redis_firewall_for_ip(
                    previous_public_ip,
                    client.config.redis_port,
                )
                cloud["redis_firewall_deleted_at"] = time.time()
            cloud.update({
                "instance_state": "stopped",
                "stopped_mode": state.get("stopped_mode") or "StopCharging",
                "stopped_at": time.time(),
                "stopped_public_ip": previous_public_ip,
            })
            for field in (
                "public_ip",
                "private_ip",
                "redis_firewall",
                "redis_firewall_allowed_at",
                "redis_firewall_error",
                "redis_firewall_error_at",
                "power_error",
                "power_error_at",
            ):
                cloud.pop(field, None)
            target["status"] = "instance_stopped"
            target["cloud"] = cloud
            target["updated_at"] = time.time()
            _upsert_public_task(target)
            if _bus:
                _bus.publish({
                    "type": "public_task_cloud_stopped",
                    "task_id": task_id,
                    "worker_id": target.get("worker_id", ""),
                    "instance_id": instance_id,
                    "stopped_mode": cloud["stopped_mode"],
                })
            log.info(
                "云 ECS 已进入节省停机模式: task=%s instance=%s",
                task_id,
                instance_id,
            )
        except Exception as exc:  # noqa: BLE001
            try:
                target = _find_public_task(task_id)
                cloud = dict(target.get("cloud") or {})
                if cloud.get("instance_id") == instance_id and not cloud.get("released_at"):
                    cloud.update({
                        "power_error": str(exc),
                        "power_error_at": time.time(),
                    })
                    target["status"] = "instance_stop_failed"
                    target["cloud"] = cloud
                    target["updated_at"] = time.time()
                    _upsert_public_task(target)
            except Exception:
                pass
            log.error(
                "等待云 ECS 停止失败: task=%s instance=%s error=%s",
                task_id,
                instance_id,
                exc,
            )
        finally:
            with _cloud_power_lock:
                _cloud_power_instances.discard(instance_id)

    with _cloud_power_lock:
        if instance_id in _cloud_power_instances:
            return
        _cloud_power_instances.add(instance_id)
    threading.Thread(
        target=_runner,
        name=f"cloud-stop-{instance_id}",
        daemon=True,
    ).start()


def _schedule_cloud_instance_release(
    task_id: str,
    instance_id: str,
    *,
    reason: str = "manual",
    timeout: float = 180.0,
) -> None:
    """后台重试删除 ECS，避免 Initializing 状态迫使管理员反复点击。"""
    if not task_id or not instance_id:
        return

    def _runner() -> None:
        from .cloud import AliyunEcsClient

        deadline = time.time() + max(5.0, timeout)
        client = AliyunEcsClient()
        last_error = ""
        try:
            while time.time() <= deadline:
                try:
                    response = client.delete_instance(instance_id, force=True)
                    last_error = ""
                    break
                except Exception as exc:  # noqa: BLE001
                    last_error = str(exc)
                    if any(code in last_error for code in (
                        "InvalidInstanceId.NotFound",
                        "Forbidden.InstanceNotFound",
                        "InstanceNotFound",
                    )):
                        response = {"already_absent": True}
                        last_error = ""
                        break
                    try:
                        target = _find_public_task(task_id)
                        cloud = dict(target.get("cloud") or {})
                        if cloud.get("instance_id") != instance_id or cloud.get("released_at"):
                            return
                        cloud.update({
                            "release_state": "retrying",
                            "release_error": last_error,
                            "release_error_at": time.time(),
                        })
                        target["cloud"] = cloud
                        target["updated_at"] = time.time()
                        _upsert_public_task(target)
                    except Exception:
                        pass
                    time.sleep(3)
            else:
                response = None

            target = _find_public_task(task_id)
            cloud = dict(target.get("cloud") or {})
            if cloud.get("instance_id") != instance_id or cloud.get("released_at"):
                return
            if last_error:
                cloud.update({
                    "release_state": "failed",
                    "release_error": last_error,
                    "release_error_at": time.time(),
                })
                target["cloud"] = cloud
                target["updated_at"] = time.time()
                _upsert_public_task(target)
                log.error("后台释放云 ECS 超时: task=%s instance=%s error=%s", task_id, instance_id, last_error)
                return

            _mark_cloud_instance_released(task_id, instance_id, reason=reason, response=response)
            log.info("后台释放云 ECS 完成: task=%s instance=%s", task_id, instance_id)
        finally:
            with _cloud_release_lock:
                _cloud_release_instances.discard(instance_id)
            _cloud_release_retry_slots.release()

    with _cloud_release_lock:
        if instance_id in _cloud_release_instances:
            return
        if not _cloud_release_retry_slots.acquire(blocking=False):
            # 释放意图已经保存，留给下一轮协调器处理。
            return
        _cloud_release_instances.add(instance_id)
    threading.Thread(target=_runner, name=f"cloud-release-{instance_id}", daemon=True).start()


def _mark_cloud_instance_released(
    task_id: str,
    instance_id: str,
    *,
    reason: str,
    response: dict,
) -> None:
    """把阿里云删除结果合并回任务，并清理 Redis 防火墙。"""
    from .cloud import delete_redis_firewall_for_ip

    target = _find_public_task(task_id)
    cloud = dict(target.get("cloud") or {})
    if cloud.get("instance_id") != instance_id or cloud.get("released_at"):
        return
    public_ip = str(cloud.get("public_ip") or "")
    if public_ip and not cloud.get("redis_firewall_deleted_at"):
        cloud["redis_firewall_delete"] = delete_redis_firewall_for_ip(public_ip)
        cloud["redis_firewall_deleted_at"] = time.time()
    def mark_released(current: dict) -> bool:
        # 清理防火墙期间可能收到订单回执，只合并本实例的释放字段。
        live = current.get("cloud") or {}
        if live.get("instance_id") != instance_id or live.get("released_at"):
            return False
        for key in ("redis_firewall_delete", "redis_firewall_deleted_at"):
            if key in cloud:
                live[key] = cloud[key]
        live.update(released_at=time.time(), release_reason=reason,
                    release_response=response, release_state="released")
        live.pop("release_error", None)
        live.pop("release_error_at", None)
        current["updated_at"] = time.time()
        target.update(current)
        return True

    if not PublicTaskRepository(PUBLIC_TASKS_PATH).mutate_task(task_id, mark_released):
        return
    archive = getattr(_store, "record_application", None)
    if callable(archive):
        archive(target)
    if _bus:
        _bus.publish({
            "type": "public_task_cloud_released",
            "task_id": task_id,
            "worker_id": target.get("worker_id", ""),
            "instance_id": instance_id,
        })
    if reason == "job_success":
        if _bus:
            _bus.publish({
                "type": "cloud_instance_released", "job_id": target.get("job_id", ""),
                "worker_id": target.get("worker_id", ""), "instance_id": instance_id,
                "reason": reason,
            })
        if _store:
            _store.record_operation(
                "cloud_instance_released", label=target.get("label") or task_id,
                task_id=task_id, worker_id=target.get("worker_id", ""),
                owner_admin_id=_task_owner_id(target), detail=f"成功后自动释放 {instance_id}",
            )


def _schedule_cloud_instances_release_batch(
    instances: list[tuple[str, str]],
    *,
    reason: str = "manual",
) -> None:
    """批量释放 ECS；批量请求失败时回退到逐台自动重试。"""
    unique: dict[str, str] = {}
    for task_id, instance_id in instances:
        task_id = str(task_id or "")
        instance_id = str(instance_id or "")
        if task_id and instance_id:
            unique.setdefault(instance_id, task_id)
    if not unique:
        return

    with _cloud_release_lock:
        claimed = {
            instance_id: task_id
            for instance_id, task_id in unique.items()
            if instance_id not in _cloud_release_instances
        }
        _cloud_release_instances.update(claimed)
    if not claimed:
        return

    def _runner() -> None:
        from .cloud import AliyunEcsClient

        rescheduled: set[str] = set()
        items = list(claimed.items())
        try:
            client = AliyunEcsClient()
            # 控制 URL 长度，同时避免单批某台 Initializing 影响太多已就绪实例。
            for offset in range(0, len(items), 50):
                chunk = items[offset:offset + 50]
                instance_ids = [instance_id for instance_id, _task_id in chunk]
                try:
                    response = client.delete_instances(instance_ids, force=True)
                except Exception as exc:  # noqa: BLE001
                    log.warning(
                        "批量释放云 ECS 失败，回退逐台重试: count=%s error=%s",
                        len(chunk),
                        exc,
                    )
                    for instance_id, task_id in chunk:
                        with _cloud_release_lock:
                            _cloud_release_instances.discard(instance_id)
                        _schedule_cloud_instance_release(
                            task_id,
                            instance_id,
                            reason=reason,
                        )
                        rescheduled.add(instance_id)
                    continue

                for instance_id, task_id in chunk:
                    try:
                        _mark_cloud_instance_released(
                            task_id,
                            instance_id,
                            reason=reason,
                            response=response,
                        )
                    except Exception as exc:  # noqa: BLE001
                        log.error(
                            "批量释放 ECS 后回写状态失败，转逐台收口: task=%s instance=%s error=%s",
                            task_id,
                            instance_id,
                            exc,
                        )
                        with _cloud_release_lock:
                            _cloud_release_instances.discard(instance_id)
                        _schedule_cloud_instance_release(
                            task_id,
                            instance_id,
                            reason=reason,
                        )
                        rescheduled.add(instance_id)
        except Exception as exc:  # noqa: BLE001
            log.error("批量释放 ECS 后台任务异常，转逐台收口: %s", exc)
            for instance_id, task_id in items:
                if instance_id in rescheduled:
                    continue
                with _cloud_release_lock:
                    _cloud_release_instances.discard(instance_id)
                _schedule_cloud_instance_release(
                    task_id,
                    instance_id,
                    reason=reason,
                )
                rescheduled.add(instance_id)
        finally:
            with _cloud_release_lock:
                for instance_id in claimed:
                    if instance_id not in rescheduled:
                        _cloud_release_instances.discard(instance_id)

    threading.Thread(
        target=_runner,
        name="cloud-release-batch",
        daemon=True,
    ).start()


def _request_public_task_cloud_release(
    task_id: str,
    request: Request | None = None,
    *,
    schedule_release: bool = True,
    reload_workers: bool = True,
) -> dict:
    """终止任务并标记释放；批量路径可延后合并调用阿里云。"""
    target = _find_public_task(task_id)
    _require_task_access(request, target)
    cloud = dict(target.get("cloud") or {})
    instance_id = str(cloud.get("instance_id") or "")
    if not instance_id:
        raise HTTPException(400, "该任务没有绑定阿里云实例")
    if cloud.get("released_at"):
        return {"status": "ok", "message": "云实例已释放", "task": target}
    if cloud.get("release_reason") == "job_success" and cloud.get("release_state") in {"pending", "retrying"}:
        return {"status": "ok", "message": "成功订单正在自动释放云实例", "task": target,
                "release_pending": True}
    was_terminal = target.get("status") in TERMINAL_PUBLIC_TASK_STATUSES
    from .config import delete_worker_decl
    from .models import ControlSignal

    worker_id = target.get("worker_id", "")
    job_id = str(target.get("job_id") or "")
    worker = _public_task_worker_snapshot([target]).get(worker_id) if worker_id else None
    if (
        _store
        and job_id
        and worker
        and str(worker.get("current_job_id") or "") == job_id
    ):
        _store.mark_attempt_started(job_id)
    dropped = _drop_public_task_job(target)
    now = time.time()
    cloud.update({
        "release_requested_at": cloud.get("release_requested_at") or now,
        "release_reason": "manual",
        "release_state": "pending",
    })
    target["cloud"] = cloud
    target["status"] = "terminated"
    target["reason"] = "manual_cloud_release"
    target["terminated_at"] = target.get("terminated_at") or now
    target["updated_at"] = now
    _upsert_public_task(target)

    existing_result = _store.get_result(job_id) if _store and job_id else None
    if (
        not was_terminal
        and _store
        and job_id
        and _store.is_attempt_started(job_id)
        and not (existing_result and bool(existing_result.get("success")))
    ):
        _record_admin_result(target, "manual_cloud_release", f"管理员释放云服务器 {instance_id}")
    if worker_id and _bus:
        if job_id:
            _bus.push_signal(ControlSignal(
                signal="cancel",
                worker_id=worker_id,
                job_id=job_id,
                reason="manual_cloud_release",
                detail=f"管理员释放云服务器 {instance_id}",
            ))
        _bus.push_signal(ControlSignal(
            signal="shutdown",
            worker_id=worker_id,
            job_id=job_id,
            reason="manual_cloud_release",
            detail=f"管理员释放云服务器 {instance_id}",
        ))
        _bus.forget_worker(worker_id)
    if worker_id:
        _deleted_workers.add(worker_id)
        delete_worker_decl(worker_id)
        if reload_workers:
            _reload_worker_configs()
    if schedule_release:
        _schedule_cloud_instance_release(task_id, instance_id, reason="manual")
    _record_admin_operation(
        "cloud_instance_release_requested",
        task=target,
        detail=f"后台释放 {instance_id}，dropped_queued_job={dropped}",
    )
    return {
        "status": "ok",
        "message": "任务已终止；云实例将在进入可删除状态后自动释放",
        "release_pending": True,
        "task": target,
    }


@app.post("/admin/public-tasks/{task_id}/release-cloud")
def admin_release_public_task_cloud(task_id: str, request: Request = None):
    """立即终止任务，并在后台自动重试释放绑定的云 ECS。"""
    return _request_public_task_cloud_release(task_id, request)


@app.post("/admin/public-tasks/release-all-clouds")
def admin_release_all_public_task_clouds(
    request: Request = None,
    body: dict | None = None,
):
    """终止并批量释放指定任务仍由系统管理的云抢票服务器。"""
    raw_task_ids = (body or {}).get("task_ids") if body is not None else None
    task_id_scope = None
    if raw_task_ids is not None:
        if not isinstance(raw_task_ids, list):
            raise HTTPException(400, "task_ids 必须是数组")
        if len(raw_task_ids) > 1000:
            raise HTTPException(400, "一次最多释放 1000 个任务")
        task_id_scope = {str(task_id) for task_id in raw_task_ids if str(task_id)}
    user = _request_admin(request)
    queued = already_pending = 0
    now = time.time()
    if task_id_scope is None:
        task_id_scope = {str(row["task_id"]) for row in _public_task_snapshot() if row.get("task_id")}

    def enqueue(task: dict) -> bool:
        nonlocal queued, already_pending
        cloud = dict(task.get("cloud") or {})
        if not _visible_task(task, user) or not cloud.get("instance_id") or cloud.get("released_at"):
            return False
        if cloud.get("release_requested_at") and cloud.get("release_state") != "failed":
            already_pending += 1
            return False
        cloud.update({"release_requested_at": now, "release_state": "queued", "release_reason": "manual"})
        cloud.pop("release_error", None)
        cloud.pop("release_error_at", None)
        task.update({"cloud": cloud, "updated_at": now})
        queued += 1
        return True

    PublicTaskRepository(PUBLIC_TASKS_PATH).mutate_tasks(task_id_scope, enqueue)
    return {
        "status": "accepted", "requested": queued + already_pending, "queued": queued,
        "already_pending": already_pending, "released": 0, "failed": 0,
    }


def _reconcile_cloud_releases_once() -> None:
    """从持久化任务恢复释放操作，每轮只领取当前有处理容量的实例。"""
    with _cloud_release_lock:
        in_flight = set(_cloud_release_instances)
    capacity = 50 - len(in_flight)
    if capacity <= 0:
        return
    by_reason: dict[str, list[tuple[str, str]]] = {}
    prepared = False
    repository = PublicTaskRepository(PUBLIC_TASKS_PATH)
    for task in repository.pending_cloud_releases(capacity, in_flight):
        if capacity <= 0:
            break
        task_id = str(task.get("task_id") or "")
        cloud = task.get("cloud") or {}
        instance_id = str(cloud.get("instance_id") or "")
        state = cloud.get("release_state")
        if (not task_id or not instance_id or not cloud.get("release_requested_at")
                or cloud.get("released_at") or state == "failed" or instance_id in in_flight):
            continue
        reason = str(cloud.get("release_reason") or "manual")
        if state == "queued":
            try:
                _request_public_task_cloud_release(
                    task_id, schedule_release=False, reload_workers=False,
                )
                prepared = True
            except Exception as exc:  # noqa: BLE001
                log.warning("登记待释放实例失败，下轮继续: %s", type(exc).__name__)
                continue
        by_reason.setdefault(reason, []).append((task_id, instance_id))
        in_flight.add(instance_id)
        capacity -= 1
    if prepared:
        _reload_worker_configs()
    for reason, instances in by_reason.items():
        _schedule_cloud_instances_release_batch(instances, reason=reason)


def _find_public_task(task_id: str) -> dict:
    task = PublicTaskRepository(PUBLIC_TASKS_PATH).find_task(task_id)
    if task:
        return task
    raise HTTPException(404, "用户任务不存在")


@app.post("/admin/public-tasks/{task_id}/stop-instance")
def admin_stop_public_task_instance(task_id: str, request: Request = None):
    """停止任务绑定的 ECS，并明确请求阿里云节省停机模式。"""
    target = _find_public_task(task_id)
    _require_task_access(request, target)
    if target.get("status") in TERMINAL_PUBLIC_TASK_STATUSES:
        raise HTTPException(409, "该任务已终止，不能停止实例")
    cloud = dict(target.get("cloud") or {})
    instance_id = str(cloud.get("instance_id") or "")
    if not instance_id or cloud.get("released_at"):
        raise HTTPException(400, "该任务没有可停止的阿里云实例")
    if target.get("status") == "instance_stopped":
        return {
            "status": "ok",
            "message": "ECS 已处于节省停机模式",
            "task": _decorate_public_tasks([target])[0],
        }
    if target.get("status") == "instance_stopping":
        _schedule_cloud_instance_stop(task_id, instance_id)
        return {
            "status": "ok",
            "message": "ECS 正在停止，请稍候",
            "task": _decorate_public_tasks([target])[0],
        }
    if target.get("status") == "instance_starting":
        raise HTTPException(409, "ECS 正在启动，请等待启动完成后再停止")

    from .cloud import AliyunEcsClient
    from .models import ControlSignal

    client = AliyunEcsClient()
    try:
        response = client.stop_instance(
            instance_id,
            economical=True,
            force=False,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"停止阿里云 ECS 失败：{exc}") from exc

    worker_id = str(target.get("worker_id") or "")
    job_id = str(target.get("job_id") or "")
    dropped = _drop_public_task_job(target)
    now = time.time()
    cloud.update({
        "instance_state": "stopping",
        "stop_requested_at": now,
        "stop_mode": "StopCharging",
        "stop_response": response,
    })
    cloud.pop("power_error", None)
    cloud.pop("power_error_at", None)
    existing_result = _store.get_result(job_id) if _store and job_id else None
    if (
        _store
        and job_id
        and _store.is_attempt_started(job_id)
        and not (existing_result and bool(existing_result.get("success")))
    ):
        _record_admin_result(
            target,
            "manual_instance_stop",
            f"管理员停止云实例 {instance_id}（节省停机模式）",
        )
    target["cloud"] = cloud
    target["status"] = "instance_stopping"
    target["stopped_job_id"] = job_id
    target["job_id"] = ""
    target["updated_at"] = now
    _upsert_public_task(target)
    if worker_id and job_id and _bus:
        _bus.push_signal(ControlSignal(
            signal="cancel",
            worker_id=worker_id,
            job_id=job_id,
            reason="manual_instance_stop",
            detail=f"管理员停止云实例 {instance_id}（节省停机模式）",
        ))
    _schedule_cloud_instance_stop(task_id, instance_id)
    _record_admin_operation(
        "cloud_instance_stop_requested",
        task=target,
        detail=(
            f"停止 {instance_id}，StoppedMode=StopCharging，"
            f"dropped_queued_job={dropped}"
        ),
    )
    return {
        "status": "ok",
        "message": "ECS 正在停止，停止后将进入节省停机模式",
        "task": _decorate_public_tasks([target])[0],
    }


@app.post("/admin/public-tasks/{task_id}/start-instance")
def admin_start_public_task_instance(task_id: str, request: Request = None):
    """启动已节省停机的 ECS，Worker 上线后自动重新派发任务。"""
    target = _find_public_task(task_id)
    _require_task_access(request, target)
    if target.get("status") in TERMINAL_PUBLIC_TASK_STATUSES:
        raise HTTPException(409, "该任务已终止，不能启动实例")
    cloud = dict(target.get("cloud") or {})
    instance_id = str(cloud.get("instance_id") or "")
    worker_id = str(target.get("worker_id") or "")
    if not instance_id or cloud.get("released_at"):
        raise HTTPException(400, "该任务没有可启动的阿里云实例")
    if not worker_id:
        raise HTTPException(400, "任务缺少 worker_id，不能启动实例")
    if target.get("status") in {"instance_starting", "worker_booting"} and cloud.get("start_requested_at"):
        from .cloud import AliyunConfig

        _schedule_public_task_dispatch(
            task_id,
            worker_id,
            AliyunConfig.from_env().worker_boot_timeout,
        )
        return {
            "status": "ok",
            "message": "ECS 正在启动，请稍候",
            "task": _decorate_public_tasks([target])[0],
        }
    if target.get("status") != "instance_stopped":
        raise HTTPException(409, "ECS 尚未停止完成，请刷新状态后重试")

    from .cloud import AliyunEcsClient

    client = AliyunEcsClient()
    try:
        response = client.start_instance(instance_id)
    except Exception as exc:  # noqa: BLE001
        cloud.update({
            "power_error": str(exc),
            "power_error_at": time.time(),
        })
        target["cloud"] = cloud
        target["updated_at"] = time.time()
        _upsert_public_task(target)
        raise HTTPException(500, f"启动阿里云 ECS 失败：{exc}") from exc

    now = time.time()
    cloud.update({
        "instance_state": "starting",
        "start_requested_at": now,
        "start_response": response,
    })
    for field in (
        "stopped_at",
        "power_error",
        "power_error_at",
        "redis_firewall_deleted_at",
    ):
        cloud.pop(field, None)
    target["cloud"] = cloud
    target["status"] = "instance_starting"
    target["job_id"] = ""
    target["updated_at"] = now
    target["instance_start_count"] = int(target.get("instance_start_count") or 0) + 1
    _upsert_public_task(target)
    _schedule_public_task_dispatch(
        task_id,
        worker_id,
        client.config.worker_boot_timeout,
    )
    _record_admin_operation(
        "cloud_instance_start_requested",
        task=target,
        detail=f"启动 {instance_id}，等待 worker {worker_id} 上线后重新派发",
    )
    return {
        "status": "ok",
        "message": "ECS 正在启动，Worker 上线后会自动恢复抢票任务",
        "task": _decorate_public_tasks([target])[0],
    }


@app.post("/admin/public-tasks/{task_id}/pause")
def admin_pause_public_task(task_id: str, request: Request = None):
    target = _find_public_task(task_id)
    _require_task_access(request, target)
    if target.get("status") in TERMINAL_PUBLIC_TASK_STATUSES:
        raise HTTPException(409, "该任务已终止，不能暂停")
    worker_id = target.get("worker_id", "")
    job_id = target.get("job_id", "")
    if not worker_id:
        raise HTTPException(400, "任务缺少 worker_id")
    if worker_id not in _public_task_worker_snapshot([target]):
        target["status"] = "terminated"
        target["reason"] = "worker_deleted"
        target["terminated_at"] = time.time()
        _upsert_public_task(target)
        raise HTTPException(409, "该任务的 worker 已删除，任务已终止")
    from .models import ControlSignal
    dropped = _drop_public_task_job(target)
    if _bus:
        _bus.push_signal(ControlSignal(
            signal="cancel",
            worker_id=worker_id,
            job_id=job_id,
            reason="manual_pause",
            detail="管理员在抢票实例中枢点击暂停",
        ))
        _bus.publish({
            "type": "worker_pause_requested",
            "worker_id": worker_id,
            "job_id": job_id,
            "task_id": target.get("label") or task_id,
            "killed_process": True,
            "dropped_queued_job": dropped,
        })
    if dropped:
        log.info("暂停并移除排队任务，不写入订单结果: task=%s job=%s", task_id, job_id)
    target["status"] = "stopped"
    target["paused_at"] = time.time()
    target["paused_job_id"] = job_id
    _upsert_public_task(target)
    _record_admin_operation("public_task_paused", task=target, detail=f"暂停 job {job_id}")
    return {"status": "ok", "worker_id": worker_id, "job_id": job_id, "dropped_queued_job": dropped}


@app.post("/admin/public-tasks/{task_id}/resume")
def admin_resume_public_task(task_id: str, request: Request = None):
    target = _find_public_task(task_id)
    _require_task_access(request, target)
    if target.get("status") in TERMINAL_PUBLIC_TASK_STATUSES:
        raise HTTPException(409, "该任务已终止，不能恢复")
    worker_id = target.get("worker_id", "")
    job_id = target.get("job_id", "")
    if not worker_id:
        raise HTTPException(400, "任务缺少 worker_id")
    worker = _public_task_worker_snapshot([target]).get(worker_id)
    if not worker:
        target["status"] = "terminated"
        target["reason"] = "worker_deleted"
        target["terminated_at"] = time.time()
        _upsert_public_task(target)
        raise HTTPException(409, "该任务的 worker 已删除，任务已终止")
    if worker.get("status") == "offline":
        raise HTTPException(409, "该任务的 worker 已离线，不能恢复")
    assign_body = _public_task_assign_body(target)
    if not assign_body.get("pay_money") or not assign_body.get("deadline"):
        raise HTTPException(400, "该任务缺少原始抢票参数，不能自动恢复，请让用户重新提交")
    assigned = assign_worker(worker_id, assign_body)
    target["job_id"] = assigned["job_id"]
    target["assign_body"] = assign_body
    target["status"] = "queued"
    target["resumed_at"] = time.time()
    target["resume_count"] = int(target.get("resume_count") or 0) + 1
    target.pop("paused_job_id", None)
    _upsert_public_task(target)
    _record_admin_operation("public_task_resumed", task=target, detail=f"恢复 {job_id} -> {assigned['job_id']}")
    if _bus:
        _bus.publish({
            "type": "worker_resume_requested",
            "worker_id": worker_id,
            "job_id": assigned["job_id"],
            "previous_job_id": job_id,
            "task_id": target.get("label") or task_id,
        })
    return {"status": "ok", "worker_id": worker_id, "job_id": assigned["job_id"]}


@app.post("/admin/public-tasks/{task_id}/stop")
def admin_stop_public_task(task_id: str, request: Request = None):
    return admin_pause_public_task(task_id, request)


@app.delete("/admin/public-tasks/{task_id}")
def admin_delete_public_task(task_id: str, request: Request = None):
    target = _find_public_task(task_id)
    _require_task_access(request, target)
    cloud = target.get("cloud") or {}
    effective = _decorate_public_tasks([target])[0]
    effective_status = effective.get("status")
    released_after_success = bool(
        cloud.get("released_at")
        and cloud.get("release_reason") == "job_success"
    )
    if effective_status not in TERMINAL_PUBLIC_TASK_STATUSES and not released_after_success:
        raise HTTPException(409, "任务仍在进行中，请先停止任务或释放云服务器")
    if cloud.get("instance_id") and not cloud.get("released_at"):
        raise HTTPException(409, "云服务器尚未释放，请等待释放完成后再删除记录")
    worker_id = target.get("worker_id", "")
    dropped = _drop_public_task_job(target)
    if worker_id:
        delete_worker(worker_id)
    removed = _remove_public_task_record(task_id)
    if not removed:
        raise HTTPException(404, "用户任务不存在")
    _record_admin_operation("public_task_deleted", task=target, worker_id=worker_id, detail=f"删除申请，dropped_queued_job={dropped}")
    if _bus:
        _bus.publish({
            "type": "public_task_deleted",
            "task_id": task_id,
            "worker_id": worker_id,
            "owner_admin_id": _task_owner_id(target),
            "closed": True,
            "dropped_queued_job": dropped,
        })
    return {"status": "ok", "task_id": task_id, "worker_id": worker_id, "closed": True, "dropped_queued_job": dropped}


# ═══════════════════════════════════════════
#  Worker 控制台 API（指派 + 停止 + 实时状态）
# ═══════════════════════════════════════════

def _list_workers_snapshot(user: dict | None = None):
    """配置声明的 worker ∪ bus 心跳里的活 worker。

    worker 自注册：起 `main.py worker` 即往 bus 发心跳，无需在 settings.yaml 登记就能被指派。
    settings.yaml 仅提供 program/max_slots/public_ip 默认值与「离线占位」展示；活 worker 以心跳为准。
    """
    if split_enabled():
        # 网站、日志和云进程都可能读取声明，账号归属变更后不能沿用旧副本。
        global _worker_config_stamp
        try:
            stat = os.stat(SETTINGS_PATH)
            stamp = (stat.st_ino, stat.st_mtime_ns)
        except FileNotFoundError:
            stamp = ()
        if stamp != _worker_config_stamp:
            _reload_worker_configs()
            _worker_config_stamp = stamp
    # CPP 云 Worker 由 CPP 专用控制台和数据库管理，绝不投影进 B 站 Worker 列表。
    live = {
        worker_id: worker
        for worker_id, worker in ((_bus.list_workers() if _bus else {}) or {}).items()
        if str((worker or {}).get("program") or "").lower() != "cppticket"
        and not str(worker_id).startswith("cpp-cloud-")
    }
    out = {}
    # 1) 配置声明的 worker：默认 offline，有心跳则用心跳覆盖
    for wid, wc in _worker_configs.items():
        if wid in _deleted_workers:
            continue
        out[wid] = {"worker_id": wid, "status": "offline", "busy_slots": 0,
                    "max_slots": wc.max_slots, "program": wc.program, "public_ip": wc.public_ip,
                    "owner_admin_id": int(wc.owner_admin_id or _legacy_owner_id())}
        if wid in live:
            out[wid].update(_worker_heartbeat_view(live[wid]))
    # 2) 没在配置里但有心跳的 worker（纯自注册）：直接采信心跳
    for wid, w in live.items():
        if wid in _deleted_workers:
            continue
        out.setdefault(wid, {"public_ip": "", **_worker_heartbeat_view(w)})
    # 一次性公开任务 Worker 只能随活动申请展示；任务结束或记录删除后，
    # Redis 中残留的离线心跳不能再次投影成孤立 Worker 卡片。
    task_snapshot = _public_task_snapshot()
    active_worker_ids = {
        str(task.get("worker_id") or "")
        for task in task_snapshot
        if task.get("worker_id")
        and task.get("status", "queued") in ACTIVE_PUBLIC_TASK_STATUSES
    }
    task_owners = {
        str(task.get("worker_id") or ""): _task_owner_id(task)
        for task in task_snapshot
        if task.get("worker_id")
    }
    for wid, item in list(out.items()):
        if (
            (wid.startswith("public-worker-") or wid.startswith("cloud-worker-"))
            and wid not in active_worker_ids
        ):
            out.pop(wid, None)
            continue
        owner_id = int(task_owners.get(wid) or item.get("owner_admin_id") or _legacy_owner_id())
        item["owner_admin_id"] = owner_id
        if user and not _can_access_owner(user, owner_id):
            out.pop(wid, None)
    if user and _has_multi_owner_scope(user):
        owner_names = _admin_auth.owner_names(
            sorted({item["owner_admin_id"] for item in out.values()})
        )
        for item in out.values():
            item["owner_admin_name"] = owner_names[item["owner_admin_id"]]
    return out


@app.get("/workers")
def list_workers(request: Request = None):
    user = getattr(getattr(request, "state", None), "admin_user", None) if request else None
    if not user:
        return _list_workers_snapshot()
    return _cached_read("workers", user, lambda: _list_workers_snapshot(user))


def _worker_heartbeat_view(worker: dict) -> dict:
    """把过期心跳统一投影为离线，避免 Redis 残留状态继续显示忙碌。"""
    item = dict(worker or {})
    ts = float(item.get("ts") or 0)
    if (
        item.get("status") != "offline"
        and ts
        and time.time() - ts > WORKER_HEARTBEAT_OFFLINE_AFTER
    ):
        item["heartbeat_status"] = item.get("status")
        item.update({
            "status": "offline",
            "paused": False,
            "busy_slots": 0,
            "current_task_id": None,
            "current_job_id": None,
            "current": None,
        })
    return item


@app.get("/workers/{worker_id}")
def get_worker(worker_id: str, request: Request):
    workers = list_workers(request)
    if worker_id in workers:
        return workers[worker_id]
    raise HTTPException(404, "Worker 不存在")


@app.post("/workers/{worker_id}/assign")
def assign_worker(worker_id: str, body: dict, request: Request = None):
    """把一张配好的抢票单指派给指定 worker。

    号-worker 多对多自由指派，系统不做任何防重。body：
      {account_id, buyer_ids[], project_id, screen_id, sku_id, pay_money,
       deadline(ISO 或 epoch), label?, program?, retry_interval?, check_interval?}
    deadline 透传给黑盒 bot，由 bot 自己 NTP 倒计时卡点。
    """
    from .config import load_account, _parse_time
    from .models import Job
    if not _bus:
        raise HTTPException(503, "服务未就绪")
    account_id = body.get("account_id", "")
    acc = load_account(account_id)
    if not acc:
        raise HTTPException(404, f"账号 {account_id} 不存在")
    if request:
        require_account_access(request, account_id)
        visible_workers = list_workers(request)
        if worker_id not in visible_workers:
            raise HTTPException(404, "Worker 不存在")
    if not body.get("project_id"):
        raise HTTPException(400, "缺少 project_id")
    wc = _worker_configs.get(worker_id)
    # program 优先级：① body 显式 → ② worker 心跳实际上报（自注册 worker 的唯一真相）
    # → ③ settings.yaml 声明 → ④ 账号默认。
    live_program = worker_heartbeats(_bus, [worker_id]).get(worker_id, {}).get("program")
    program = (body.get("program") or live_program
               or (wc.program if wc else None) or acc.program)
    program = (program or "").strip().lower()
    from .driver import has_driver, list_drivers
    if not program:
        raise HTTPException(400, "未指定 Driver program，请将 worker 设置为 bhyg 或 biliticket")
    if not has_driver(program):
        raise HTTPException(400, f"未知 Driver program={program}，不会执行 dryrun。可用：{', '.join(list_drivers())}")
    live_program_normalized = str(live_program or "").strip().lower()
    if (
        live_program_normalized
        and live_program_normalized != program
        and {live_program_normalized, program} & TICKET_PROGRAMS
    ):
        raise HTTPException(
            409,
            f"Worker {worker_id} 固定运行 {live_program}，不能接收 {program} 任务",
        )
    declared_program = wc.program.strip().lower() if wc and wc.program else ""
    if (
        declared_program
        and declared_program != program
        and {declared_program, program} & TICKET_PROGRAMS
    ):
        raise HTTPException(
            409,
            f"Worker {worker_id} 声明为 {wc.program}，不能接收 {program} 任务",
        )
    if program in TICKET_PROGRAMS:
        missing = []
        if not body.get("screen_id"):
            missing.append("screen_id")
        if not body.get("sku_id"):
            missing.append("sku_id")
        if not body.get("pay_money"):
            missing.append("pay_money")
        if not body.get("deadline"):
            missing.append("deadline")
        if missing:
            raise HTTPException(400, f"{program} 指派缺少必要字段：" + ", ".join(missing))
    id_bind = int(body.get("id_bind", 1))
    if program == "biliticket" and id_bind not in (1, 2):
        raise HTTPException(400, "Biliticket 1.3.1 仅支持实名非邮寄票，请改用 BHYG")
    if id_bind == 0:
        contact_name = str(body.get("contact_name", "")).strip()
        contact_tel = str(body.get("contact_tel", "")).strip()
        count = int(body.get("count") or 1)
        if not contact_name:
            raise HTTPException(400, "无需实名票必须填写联系人姓名")
        if not (contact_tel.isdigit() and len(contact_tel) == 11):
            raise HTTPException(400, "无需实名票必须填写 11 位完整联系人手机号，不能使用脱敏手机号")
        if count <= 0:
            raise HTTPException(400, "购票数量必须大于 0")
        buyers = [{
            "id": 0,
            "name": contact_name,
            "tel": contact_tel,
            "personal_id": "",
            "id_type": 0,
            "uid": acc.uid,
        }]
    else:
        buyer_ids = body.get("buyer_ids", [])
        buyers = [b for b in acc.buyers if b.id in buyer_ids] if buyer_ids else list(acc.buyers)
        if not buyers:
            raise HTTPException(400, "未指定有效购票人")
        count = len(buyers)
        contact_name = str(body.get("contact_name", "")).strip()
        contact_tel = str(body.get("contact_tel", "")).strip()
        if contact_tel and not (contact_tel.isdigit() and len(contact_tel) == 11):
            raise HTTPException(400, "联系人手机号必须是 11 位完整手机号")
    # 所有成功推送由 API Collector 统一处理，Worker 内部不再执行平台专属推送。
    push_config = {"push_actions": []}
    prefill_phone = str(body.get("prefill_phone", "")).strip()
    if prefill_phone and not prefill_phone.isdigit():
        raise HTTPException(400, "预填手机号只能包含数字")
    label = body.get("label") or f"项目{body.get('project_id')}"
    job = Job.build(
        job_id=f"job-{int(time.time() * 1000)}",
        worker_id=worker_id,
        program=program,
        task_id=label,
        project_id=int(body["project_id"]),
        project_name=str(body.get("project_name") or ""),
        screen_id=int(body.get("screen_id", 0)),
        sku_id=int(body.get("sku_id", 0)),
        screen_name=body.get("screen_name", ""),
        sku_desc=body.get("sku_desc", ""),
        count=count,
        pay_money=int(body.get("pay_money", 0)),
        unit_price=int(body.get("unit_price", 0)),
        deadline=_parse_time(body.get("deadline", 0)),
        account=acc.snapshot(),
        buyers=buyers,
        action=str(body.get("action", "rush") or "rush"),
        id_bind=id_bind,
        contact_name=contact_name,
        contact_tel=contact_tel,
        prefill_phone=prefill_phone,
        push_config=push_config,
        retry_interval=float(body.get("retry_interval", 0.3)),
        check_interval=float(body.get("check_interval", 3.0)),
        enable_check_stock=bool(body.get("enable_check_stock", False)),
        after_sale_begin_delay=float(body.get("after_sale_begin_delay", 0.0)),
        stock_check_available_delay=float(body.get("stock_check_available_delay", 0.0)),
        delta=float(body.get("delta", 0.05)),
        debug=bool(body.get("debug", True)),
        hot_project=bool(body.get("hot_project", False)),
        buyer_info=str(body.get("buyer_info", "") or ""),
        x_risk_header=str(body.get("x_risk_header", "") or ""),
        advanced_mode=bool(body.get("advanced_mode", False)),
    )
    # 必须先落订单再推给远程 Worker。云主机消费很快时，反过来的顺序会让
    # job_started 先于 attempts 行到达，导致“总订单”永久漏计。
    if _store and not _store.record_attempt(job):
        raise HTTPException(503, "任务持久化失败，尚未派发，请稍后重试")
    _bus.push_job(job)
    _bus.publish({"type": "job_dispatched", "job_id": job.job_id,
                  "task_id": job.task_id, "worker_id": worker_id})
    log.info("指派 job=%s -> worker=%s account=%s buyers=%d",
             job.job_id, worker_id, account_id, count)
    return {"status": "ok", "job_id": job.job_id, "worker_id": worker_id, "buyers": count}


@app.post("/workers/{worker_id}/stop")
def stop_worker(worker_id: str, request: Request):
    """停止 worker 当前在飞 Job（立即终止，随即回 IDLE）。"""
    if not _bus:
        raise HTTPException(503, "服务未就绪")
    if worker_id not in list_workers(request):
        raise HTTPException(404, "Worker 不存在")
    from .models import ControlSignal
    _bus.push_signal(ControlSignal(
        signal="cancel",
        worker_id=worker_id,
        reason="manual_worker_stop",
        detail="管理员停止 worker 当前任务",
    ))
    _record_admin_operation("worker_stop_requested", worker_id=worker_id, detail="停止 worker 当前任务")
    _bus.publish({"type": "worker_stop_requested", "worker_id": worker_id})
    return {"status": "ok", "message": f"Worker {worker_id} 停止指令已发送"}


@app.post("/workers/{worker_id}/pause")
def pause_worker(worker_id: str, request: Request):
    """暂停 worker：挂起当前抢票进程，并停止消费新 Job。"""
    if not _bus:
        raise HTTPException(503, "服务未就绪")
    if worker_id not in list_workers(request):
        raise HTTPException(404, "Worker 不存在")
    from .models import ControlSignal
    _bus.push_signal(ControlSignal(signal="pause", worker_id=worker_id))
    _update_public_tasks_for_worker(worker_id, "stopped", paused_at=time.time())
    _record_admin_operation("worker_pause_requested", worker_id=worker_id, detail="暂停 worker")
    _bus.publish({"type": "worker_pause_requested", "worker_id": worker_id})
    return {"status": "ok", "message": f"Worker {worker_id} 暂停指令已发送"}


@app.post("/workers/{worker_id}/resume")
def resume_worker(worker_id: str, request: Request):
    """恢复 worker：继续当前抢票进程并恢复消费新 Job。"""
    if not _bus:
        raise HTTPException(503, "服务未就绪")
    if worker_id not in list_workers(request):
        raise HTTPException(404, "Worker 不存在")
    from .models import ControlSignal
    _bus.push_signal(ControlSignal(signal="resume", worker_id=worker_id))
    _update_public_tasks_for_worker(worker_id, "running", resumed_at=time.time())
    _record_admin_operation("worker_resume_requested", worker_id=worker_id, detail="恢复 worker")
    _bus.publish({"type": "worker_resume_requested", "worker_id": worker_id})
    return {"status": "ok", "message": f"Worker {worker_id} 恢复指令已发送"}


@app.post("/workers/{worker_id}/logs/watch")
def watch_worker_logs(worker_id: str, request: Request, ttl: float = 30.0):
    """登记「正在看 worker_id 的实时日志」（前端打开日志面板时调，周期续期）。

    按需订阅：worker 仅在被 watch 时才推 worker_log 流，把 N 个 worker 同时刷屏的日志洪流
    降到只推正在被查看的那台。RedisBus 真生效；InMemory 单机恒推（no-op）。续期周期 < ttl 即可。"""
    if not _bus:
        raise HTTPException(503, "服务未就绪")
    live_worker = worker_id in list_workers(request)
    if not live_worker:
        task = next(
            (
                item for item in _public_task_snapshot()
                if str(item.get("worker_id") or "") == worker_id
            ),
            None,
        )
        if not task:
            raise HTTPException(404, "Worker 不存在")
        _require_owner_access(request, _task_owner_id(task))
    if live_worker:
        _bus.mark_log_interest(worker_id, ttl=ttl)
    return {
        "status": "ok",
        "worker_id": worker_id,
        "ttl": ttl,
        "historical": not live_worker,
    }


@app.get("/workers/{worker_id}/logs/recent")
def recent_worker_logs(worker_id: str, request: Request, limit: int = 300,
                       after_id: int | None = None, before_id: int | None = None):
    historical = worker_id not in list_workers(request)
    if historical:
        # 成功后自动释放、手动删除/恢复的实例不再出现在实时 Worker 列表，
        # 但其日志仍是当前管理员名下任务的历史数据，不能因此返回 404。
        task = next(
            (
                item for item in _public_task_snapshot()
                if str(item.get("worker_id") or "") == worker_id
            ),
            None,
        )
        if not task:
            raise HTTPException(404, "Worker 不存在")
        _require_owner_access(request, _task_owner_id(task))
    limit = max(1, min(int(limit or 300), 1000))
    if after_id is not None or before_id is not None:
        if _bus and not historical and before_id is None:
            _bus.mark_log_interest(worker_id, ttl=45)
        if not _store:
            return {"lines": [], "has_more": False}
        return _store.worker_log_page(
            worker_id, limit=limit, after_id=after_id, before_id=before_id,
        )
    lines = _store.get_worker_logs(worker_id, limit=limit) if _store else []
    latest_persisted_ts = max(
        (float(item.get("ts") or 0) for item in lines),
        default=0.0,
    )
    if _bus:
        events = _bus.recent_events(1000)
        for ev in events:
            if ev.get("worker_id") != worker_id:
                continue
            # 数据库中的真实重复行（例如二维码相同横条）必须全部保留。Redis List
            # 只补充尚未来得及持久化的新事件，不再对完整结果做内容去重。
            if float(ev.get("ts") or 0) <= latest_persisted_ts:
                continue
            if ev.get("type") == "worker_log":
                for line in ev.get("lines") or []:
                    lines.append({"ts": ev.get("ts"), "line": line, "job_id": ev.get("job_id"), "task_id": ev.get("task_id")})
            elif ev.get("type") == "worker_error":
                lines.append({
                    "ts": ev.get("ts"),
                    "line": f"[错误] {ev.get('reason', '')}: {ev.get('detail', '')}",
                    "error": True,
                    "job_id": ev.get("job_id"),
                    "task_id": ev.get("task_id"),
                })
    lines.sort(key=lambda x: x.get("ts") or 0)
    return {"lines": lines[-limit:]}


def _reload_worker_configs():
    """重读 settings.yaml 刷新内存里的 worker 声明（创建/删除声明后调用，让 /workers 立即反映）。"""
    global _worker_configs
    from .config import load_settings, load_workers
    _worker_configs = {w.worker_id: w for w in load_workers(load_settings())}


def _start_local_worker(w) -> bool:
    """InMemoryBus 本地模式下，在 API 进程内自动拉起 WorkerAgent。"""
    if not _bus:
        return False
    from .bus import InMemoryBus
    if not isinstance(_bus, InMemoryBus):
        return False
    if w.worker_id in _local_agents:
        return True
    import threading
    from .worker_agent import WorkerAgent
    agent = WorkerAgent(w.worker_id, _bus, max_slots=w.max_slots,
                        program=w.program, public_ip=w.public_ip)
    _local_agents[w.worker_id] = agent
    threading.Thread(target=agent.run, daemon=True, name=f"worker-{w.worker_id}").start()
    log.info("InMemoryBus 本地模式：WorkerAgent 已自动启动 (id=%s, program=%s, slots=%d)",
             w.worker_id, w.program, w.max_slots)
    return True


@app.get("/drivers")
def list_registered_drivers():
    """列出当前进程已注册的 Driver，前端用于避免填错 program 后落入错误执行路径。"""
    from .driver import list_drivers
    return {"drivers": list_drivers()}


@app.post("/workers")
def create_worker(body: dict, request: Request):
    """创建（声明）一个 worker：写入 settings.yaml，控制台立即显示离线占位。

    声明式——不远程拉起进程。worker 真正上线仍需在那台机器起 `main.py worker`（自注册）；
    本端点只是把它登记好（设 program/max_slots/public_ip 默认值 + 占个离线位）。
    body: {worker_id, program?, max_slots?, public_ip?}
    """
    from .config import save_worker_decl
    worker_id = (body.get("worker_id") or "").strip()
    if not worker_id:
        raise HTTPException(400, "缺少 worker_id")
    _deleted_workers.discard(worker_id)
    if worker_id in _worker_configs:
        raise HTTPException(409, f"Worker {worker_id} 已存在")
    from .driver import has_driver, list_drivers
    program = (body.get("program") or "bhyg").strip().lower()
    if not has_driver(program):
        raise HTTPException(400, f"未知 Driver program={program}，可用：{', '.join(list_drivers())}")
    decl = {"worker_id": worker_id,
            "program": program,
            "max_slots": int(body.get("max_slots", 1)),
            "public_ip": body.get("public_ip", ""),
            "owner_admin_id": int(_request_admin(request)["id"])}
    save_worker_decl(decl)
    _reload_worker_configs()
    _read_cache.invalidate("workers")
    local_started = _start_local_worker(_worker_configs[worker_id]) if worker_id in _worker_configs else False
    if _bus:
        _bus.publish({"type": "worker_declared", "worker_id": worker_id})
    log.info("声明 worker=%s program=%s slots=%d", worker_id, decl["program"], decl["max_slots"])
    hint = "本地模式：Worker 已在 API 进程内自动启动，可直接指派。"
    if not local_started:
        hint = (f"跨进程/分布式模式：去 worker 机器上运行：WORKER_ID={worker_id} "
                f"MAX_SLOTS={decl['max_slots']} WORKER_PROGRAM={decl['program']} python3 main.py worker")
    return {"status": "ok", "worker_id": worker_id,
            "hint": hint}


@app.delete("/workers/{worker_id}")
def delete_worker(worker_id: str, request: Request = None):
    """删除 worker：取消在飞任务、停止本地 WorkerAgent、移除声明与心跳。"""
    from .config import delete_worker_decl
    from .models import ControlSignal
    if request and worker_id not in list_workers(request):
        raise HTTPException(404, "Worker 不存在")
    _deleted_workers.add(worker_id)
    removed_decl = delete_worker_decl(worker_id)
    if _bus:
        _bus.push_signal(ControlSignal(
            signal="shutdown",
            worker_id=worker_id,
            reason="worker_deleted",
            detail="管理员移除 worker",
        ))
    agent = _local_agents.pop(worker_id, None)
    if agent:
        agent.stop(cancel_running=True, announce_offline=False, reason="worker_deleted", detail="管理员移除 worker")
    _reload_worker_configs()
    _read_cache.invalidate("workers")
    terminated = _update_public_tasks_for_worker(
        worker_id,
        "terminated",
        reason="worker_deleted",
        terminated_at=time.time(),
    )
    if _bus:
        _bus.forget_worker(worker_id)
        _bus.publish({
            "type": "worker_deleted",
            "worker_id": worker_id,
            "killed": bool(agent),
            "removed_decl": bool(removed_decl),
            "terminated_tasks": terminated,
        })
    _record_admin_operation("worker_deleted", worker_id=worker_id, detail=f"移除 worker，终止任务 {terminated} 个")
    if not removed_decl:
        # 声明里没有，但可能是个纯自注册的僵尸——forget_worker 已尝试清心跳
        log.info("删除 worker=%s（无 settings 声明，已清心跳）", worker_id)
    return {"status": "ok", "worker_id": worker_id, "killed": bool(agent), "removed_decl": bool(removed_decl), "terminated_tasks": terminated}


# ═══════════════════════════════════════════
#  账号管理 API（号池）
# ═══════════════════════════════════════════

@app.get("/accounts")
def list_accounts(request: Request):
    if "text/html" in request.headers.get("accept", ""):
        return _dashboard_index_response()
    user = _request_admin(request)
    return _cached_read(
        "accounts_full",
        user,
        lambda: _read_accounts_public(user),
    )


@app.post("/accounts/{account_id}/browser-extension-launch")
def issue_account_extension_launch(account_id: str, body: dict, request: Request):
    """网页取得加密启动资料；登录 Cookie 只在扩展中解密。"""
    from .config import load_account
    from .browser_extension import encrypt_extension_launch

    account_id = _canonical_account_id(account_id)
    actor = require_account_access(request, account_id)
    account = load_account(account_id)
    if not account:
        raise HTTPException(404, "账号不存在")
    cookie = _cookie_export(account.cookie or {})
    if not cookie.get("SESSDATA") or str(getattr(account, "cookie_status", "") or "") in {"invalid", "missing"}:
        raise HTTPException(400, "账号 Cookie 已失效或不完整，请重新登录")
    payload = {
        "account": {"id": account_id, "uid": str(account.uid or ""), "username": account.username},
        "cookies": [
            {"name": name, "value": value, "domain": ".bilibili.com", "path": "/",
             "secure": True, "httpOnly": name == "SESSDATA", "sameSite": "Lax"}
            for name, value in cookie.items() if value
        ],
        "start_url": "https://www.bilibili.com/",
    }
    try:
        encrypted = encrypt_extension_launch(
            payload, public_key=body.get("public_key"), challenge=body.get("challenge"),
        )
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    log.info("签发 Edge 扩展加密启动资料: account=%s actor=%s", account_id, actor["id"])
    return JSONResponse(content=encrypted, headers={"Cache-Control": "no-store"})


@app.get("/browser-extension/download")
def download_edge_extension():
    """公开下载扩展代码；包中不包含任何账号、私钥或本机运行资料。"""
    path = os.path.join(ROOT, "browser-extension", "dist", "ticket-bilibili-edge.zip")
    if not os.path.isfile(path):
        raise HTTPException(503, "Edge 扩展安装包暂不可用，请联系管理员") from None
    return FileResponse(
        path, media_type="application/zip", filename="ticket-bilibili-edge.zip",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/accounts/{account_id}/cookie")
def get_account_cookie(account_id: str, request: Request):
    from .config import load_account

    acc = load_account(account_id)
    if not acc:
        raise HTTPException(404, f"账号 {account_id} 不存在")
    require_account_access(request, account_id)
    cookie = _cookie_export(acc.cookie or {})
    return {
        "account_id": account_id,
        "uid": acc.uid,
        "username": acc.username,
        "cookie": cookie,
        "cookie_text": _cookie_text(cookie),
    }


@app.delete("/accounts/{account_id}")
def delete_account(account_id: str, request: Request):
    """从当前账号仓库删除账号。"""
    path = ACCOUNTS_PATH
    if not postgres_enabled() and not os.path.exists(path):
        raise HTTPException(404, "accounts.yaml 不存在")
    require_account_access(request, account_id)
    if not AccountRepository(path).remove(account_id):
        raise HTTPException(404, f"账号 {account_id} 不存在")
    _read_cache.invalidate("accounts_full")
    _read_cache.invalidate("accounts_summary")
    if _bus:
        _bus.publish({"type": "account_deleted", "account_id": account_id})
    return {"status": "ok"}


@app.post("/accounts/save")
def save_account(body: dict, request: Request):
    """创建或更新账号（写入 accounts.yaml）。"""
    account_id = body.get("account_id", "")
    if not account_id:
        raise HTTPException(400, "缺少 account_id")
    user = _request_admin(request)
    from .config import load_account
    existing = load_account(_canonical_account_id(str(account_id)))
    if existing:
        _require_owner_access(request, existing.owner_admin_id or _legacy_owner_id())
    cookie = _normalize_cookie_dict(body.get("cookie") or {})
    validation = _validate_bilibili_cookie(cookie) if cookie.get("sess_data") else {"logged_in": False, "error": "未提供 cookie"}
    uid = _safe_int(validation.get("uid") or body.get("uid") or cookie.get("DedeUserID") or 0)
    if validation.get("logged_in"):
        body["uid"] = uid
        body["username"] = validation.get("username") or body.get("username", "")
        for field in (
            "vip_status", "vip_type", "vip_label", "vip_due_date",
            "level", "level_info",
        ):
            body[field] = validation.get(field)
        cookie["DedeUserID"] = str(body["uid"] or cookie.get("DedeUserID") or "")
    elif uid > 0:
        body["uid"] = uid
        cookie["DedeUserID"] = str(uid)
    if uid > 0:
        account_id = f"bili_{uid}"
        body["account_id"] = account_id
        existing = load_account(account_id)
        if existing:
            _require_owner_access(
                request, existing.owner_admin_id or _legacy_owner_id()
            )
    body["cookie"] = cookie
    body["cookie_status"] = validation.get("cookie_status") or ("valid" if validation.get("logged_in") else "invalid")
    body["cookie_error"] = "" if validation.get("logged_in") else validation.get("error", "")
    body["cookie_checked_at"] = time.time()
    body["owner_admin_id"] = int(user["id"])
    _save_account_record(body)
    if _bus:
        _bus.publish({"type": "account_saved", "account_id": account_id})
    return {"status": "ok", "account_id": account_id, **validation}


@app.patch("/admin/accounts/{account_id}/owner")
def reassign_account_owner(account_id: str, body: dict, request: Request):
    actor = _request_admin(request)
    if actor.get("role") != "super_admin":
        raise HTTPException(403, "仅超级管理员可以调整客户归属")
    owner_id = _safe_int(body.get("owner_admin_id"), 0)
    owner = _admin_auth.ensure_owner(owner_id)
    if not owner.get("active"):
        raise HTTPException(409, "目标代理已停用")
    canonical_id = _canonical_account_id(account_id)
    if not _update_account_fields(canonical_id, {
        "owner_admin_id": owner_id,
        "owner_changed_at": time.time(),
        "owner_changed_by": int(actor["id"]),
    }):
        raise HTTPException(404, "账号不存在")
    repository = PublicTaskRepository(PUBLIC_TASKS_PATH)
    changed = 0
    for task in repository.snapshot():
        if task.get("account_id") != canonical_id:
            continue
        task["owner_admin_id"] = owner_id
        task["owner_changed_at"] = time.time()
        repository.upsert(task)
        changed += 1
    if _store:
        _store.reassign_attempt_owner(canonical_id, owner_id)
    _read_cache.invalidate("accounts_full")
    _read_cache.invalidate("accounts_summary")
    _read_cache.invalidate("metrics")
    return {
        "status": "ok",
        "account_id": canonical_id,
        "owner_admin_id": owner_id,
        "owner_admin_name": owner["username"],
        "tasks_reassigned": changed,
    }


@app.patch("/admin/accounts/{account_id}/activity")
def reassign_account_activity(account_id: str, body: dict, request: Request):
    """持久化账号的手动活动归类；不修改历史申请和订单事实。"""
    actor = require_account_access(request, account_id)
    project_id = _safe_int(body.get("project_id"), 0)
    if project_id <= 0:
        raise HTTPException(400, "请选择目标活动")
    canonical_id = _canonical_account_id(account_id)
    if not _update_account_fields(canonical_id, {
        "activity_project_id": project_id,
        "activity_changed_at": time.time(),
        "activity_changed_by": int(actor["id"]),
    }):
        raise HTTPException(404, "账号不存在")
    event = {
        "type": "account_activity_changed",
        "account_id": canonical_id,
        "activity_project_id": project_id,
    }
    if _bus:
        _bus.publish(event)
    return {
        "status": "ok",
        "account_id": canonical_id,
        "activity_project_id": project_id,
    }


# ═══════════════════════════════════════════
#  状态 / 聚合 / 历史
# ═══════════════════════════════════════════

@app.get("/status")
def get_status(request: Request):
    """聚合状态：workers（实时心跳）+ accounts（号池强读）。"""
    user = _request_admin(request)
    return {"workers": list_workers(request), "accounts": _read_accounts_public(user)}


def _metrics_for_user(user: dict, workers: dict | None = None):
    """全局聚合指标：成功率、reason 分布、worker 状态。

    结果指标走 SQL 聚合（Store.metrics()），不再每次拉上万行——前端每 2s 轮询，
    旧实现随库增长 + 持 GIL 会拖垮事件循环导致 WS/HTTP 断连。
    """
    if not _store:
        return {}
    visible_ids = _visible_owner_ids_for(user)
    if visible_ids is None:
        m = _store.metrics(None)
    else:
        metric_rows = [_store.metrics(int(owner_id)) for owner_id in visible_ids]
        total_orders = sum(int(row.get("total_orders") or 0) for row in metric_rows)
        success_count = sum(int(row.get("success_count") or 0) for row in metric_rows)
        reasons = {}
        for row in metric_rows:
            for reason, count in (row.get("reasons") or {}).items():
                reasons[reason] = reasons.get(reason, 0) + int(count or 0)
        m = {
            "total_orders": total_orders,
            "total_attempts": total_orders,
            "success_count": success_count,
            "success_rate": round(success_count / total_orders, 4) if total_orders else 0,
            "reasons": reasons,
        }
    worker_stats = {}
    for ws in (workers if workers is not None else list_workers()).values():
        status = ws.get("status", "unknown")
        worker_stats[status] = worker_stats.get(status, 0) + 1
    m["worker_status_counts"] = worker_stats
    return m


@app.get("/metrics")
def get_metrics(request: Request):
    user = _request_admin(request)
    return _cached_read(
        "metrics",
        user,
        lambda: _metrics_for_user(user, list_workers(request)),
    )


def _ticket_catalog_super_admin(request: Request) -> dict:
    actor = _request_admin(request)
    if actor.get("role") != "super_admin":
        raise HTTPException(403, "仅超级管理员可以管理用户端票务")
    return actor


_activity_deletion_lock = threading.RLock()


def _activity_deletion_preview(project_id: int) -> tuple[dict, dict]:
    from .activity_deletion import fingerprint
    from .config import load_accounts
    if project_id <= 0:
        raise HTTPException(400, "活动 ID 无效")
    if not _store:
        raise HTTPException(503, "记录存储尚未就绪")
    tasks = _public_task_snapshot()
    scope = _store.activity_deletion_scope(project_id, tasks)
    from .cpp_business.router import repository as cpp_repository
    scope["marketplace_orders"] = sorted(set(scope["marketplace_orders"]) - cpp_repository.marketplace_order_ids())
    accounts = load_accounts()
    scope["override_ids"] = sorted(key for key, account in accounts.items() if account.activity_project_id == project_id)
    catalog = next((row for row in TicketCatalogRepository(PUBLIC_TICKET_CATALOG_PATH).snapshot() if _safe_int(row.get("project_id"), 0) == project_id), None)
    scope["catalog"] = catalog
    if not (scope["task_ids"] or scope["job_ids"] or scope["override_ids"] or catalog):
        raise HTTPException(404, "活动不存在或已删除")
    blockers = []
    decorated = _decorate_public_tasks(scope["public_tasks"]) if scope["public_tasks"] else []
    for task in decorated:
        cloud = task.get("cloud") or {}
        instance_pending = bool(cloud.get("instance_id") and not cloud.get("released_at"))
        inactive_without_job = task.get("status") in {"pending_review", "rejected", "provision_failed", "dispatch_failed"} and not task.get("job_id")
        stopped_without_instance = task.get("status") in {"stopped", "instance_stopped"} and (cloud.get("released_at") or not cloud.get("instance_id"))
        if instance_pending or (task.get("status") not in TERMINAL_PUBLIC_TASK_STATUSES and not inactive_without_job and not stopped_without_instance):
            blockers.append(str(task.get("task_id") or ""))
    live_workers = worker_heartbeats(_bus, scope["all_worker_ids"])
    if any(int((live_workers.get(worker_id) or {}).get("busy_slots") or 0) > 0 for worker_id in scope["all_worker_ids"]):
        blockers.append("正在执行的 Worker")
    scope["counts"]["accounts_preserved"] = len(set(scope["account_ids"]) | set(scope["override_ids"]))
    first = next(iter(scope["public_tasks"]), {})
    name = str((catalog or {}).get("display_name") or first.get("project_name") or (first.get("assign_body") or {}).get("project_name") or f"活动 {project_id}")
    preview = {"project_id": project_id, "name": name, "counts": scope["counts"], "can_delete": not blockers, "blocked_tasks": blockers, "confirmation_token": fingerprint(scope)}
    return scope, preview


@app.get("/admin/activities/{project_id}/deletion")
def preview_activity_deletion(project_id: int, request: Request):
    _ticket_catalog_super_admin(request)
    with _activity_deletion_lock:
        return _activity_deletion_preview(project_id)[1]


@app.post("/admin/activities/{project_id}/delete")
def delete_activity(project_id: int, body: dict, request: Request):
    actor = _ticket_catalog_super_admin(request)
    from .activity_deletion import ActivityChanged
    from .platform.xianyu import _repository
    with _activity_deletion_lock:
        scope, preview = _activity_deletion_preview(project_id)
        if not body.get("confirmation_token") or body["confirmation_token"] != preview["confirmation_token"]:
            raise HTTPException(409, "活动数据已变化，请重新打开删除菜单并确认")
        if not preview["can_delete"]:
            raise HTTPException(409, "活动仍有执行中的任务或未释放的云服务器，请先停止任务并释放服务器")
        try:
            removed = _store.delete_activity_records(scope)
        except ActivityChanged as exc:
            raise HTTPException(409, str(exc)) from exc
        if not postgres_enabled():
            repository = PublicTaskRepository(PUBLIC_TASKS_PATH)
            for task in scope["public_tasks"]:
                repository.remove(task["task_id"])
            _update_account_fields_batch({key: {"activity_project_id": 0} for key in scope["override_ids"]})
        TicketCatalogRepository(PUBLIC_TICKET_CATALOG_PATH).remove(project_id)
        if scope["marketplace_orders"]:
            _repository().delete_activity_orders(scope["marketplace_orders"])
        if _bus:
            for worker_id in scope["worker_ids"]:
                # 仅移除闲置且未被其他活动引用的残留心跳，不操作云实例。
                if worker_id.startswith(("public-worker-", "cloud-worker-")):
                    _bus.forget_worker(worker_id)
        _read_cache.invalidate()
        _record_admin_operation("activity_deleted", label=preview["name"], detail=f"删除活动 {project_id}，保留账号与购买人；申请 {preview['counts']['applications']} 条", owner_admin_id=int(actor["id"]))
        if _bus:
            _bus.publish({"type": "activity_deleted", "project_id": project_id, "worker_ids": scope["worker_ids"]})
        return {"status": "ok", "project_id": project_id, "counts": removed, "accounts_preserved": True, "worker_ids": scope["worker_ids"]}


@app.get("/admin/ticket-catalog")
def admin_ticket_catalog(request: Request):
    user = _request_admin(request)
    return _cached_read(
        "ticket_catalog_admin",
        user,
        lambda: TicketCatalogRepository(PUBLIC_TICKET_CATALOG_PATH).snapshot(),
        ttl=PUBLIC_CATALOG_CACHE_TTL_SECONDS,
    )


@app.post("/admin/ticket-catalog")
def create_ticket_catalog_item(body: dict, request: Request):
    actor = _ticket_catalog_super_admin(request)
    project_id, display_name = _ticket_catalog_item_body(body)
    created = TicketCatalogRepository(PUBLIC_TICKET_CATALOG_PATH).create(
        project_id,
        display_name,
        created_by=int(actor["id"]),
    )
    if not created:
        raise HTTPException(409, "该票务项目已添加")
    _record_admin_operation(
        "public_ticket_catalog_created",
        label=display_name,
        detail=f"发布票务项目 {project_id}",
        owner_admin_id=int(actor["id"]),
    )
    _read_cache.invalidate("ticket_catalog")
    _read_cache.invalidate("ticket_catalog_admin")
    return created


@app.patch("/admin/ticket-catalog/{project_id}")
def rename_ticket_catalog_item(project_id: int, body: dict, request: Request):
    actor = _ticket_catalog_super_admin(request)
    normalized_project_id, display_name = _ticket_catalog_item_body({
        "project_id": project_id,
        "display_name": body.get("display_name"),
    })
    renamed = TicketCatalogRepository(PUBLIC_TICKET_CATALOG_PATH).rename(
        normalized_project_id,
        display_name,
        updated_by=int(actor["id"]),
    )
    if not renamed:
        raise HTTPException(404, "票务项目不存在")
    _record_admin_operation(
        "public_ticket_catalog_renamed",
        label=display_name,
        detail=f"重命名票务项目 {normalized_project_id}",
        owner_admin_id=int(actor["id"]),
    )
    _read_cache.invalidate("ticket_catalog")
    _read_cache.invalidate("ticket_catalog_admin")
    return renamed


@app.delete("/admin/ticket-catalog/{project_id}")
def delete_ticket_catalog_item(project_id: int, request: Request):
    actor = _ticket_catalog_super_admin(request)
    repository = TicketCatalogRepository(PUBLIC_TICKET_CATALOG_PATH)
    existing = next(
        (
            item for item in repository.snapshot()
            if _safe_int(item.get("project_id"), 0) == project_id
        ),
        None,
    )
    if not existing or not repository.remove(project_id):
        raise HTTPException(404, "票务项目不存在")
    _record_admin_operation(
        "public_ticket_catalog_deleted",
        label=str(existing.get("display_name") or project_id),
        detail=f"移除票务项目 {project_id}",
        owner_admin_id=int(actor["id"]),
    )
    _read_cache.invalidate("ticket_catalog")
    _read_cache.invalidate("ticket_catalog_admin")
    return {"status": "ok", "project_id": project_id}


@app.get("/admin/bhyg/settings")
def get_bhyg_runtime_settings(request: Request):
    if _request_admin(request).get("role") != "super_admin":
        raise HTTPException(403, "全局运行参数仅超级管理员可以查看")
    from .config import load_bhyg_settings
    return load_bhyg_settings()


def _cloud_settings_admin(request: Request) -> dict:
    user = _request_admin(request)
    if user.get("role") != "super_admin":
        raise HTTPException(403, "服务器配置仅超级管理员可以管理")
    return user


def _cloud_settings_call(operation):
    from .cloud import AliyunApiError
    from .cloud_settings import CloudSettingsConflict
    import httpx
    try:
        return JSONResponse(operation(), headers={"Cache-Control": "no-store"})
    except CloudSettingsConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except AliyunApiError as exc:
        # 不回传签名请求、AccessKey 或厂商可能包含敏感信息的完整报错。
        raise HTTPException(400, f"阿里云查询失败（{exc.code}），请检查账号权限和所选资源") from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "阿里云连接失败，请稍后重试") from exc
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/admin/cloud/settings")
def get_cloud_server_settings(request: Request):
    _cloud_settings_admin(request)
    from .cloud_settings import CloudSettingsRepository
    return _cloud_settings_call(lambda: CloudSettingsRepository().snapshot())


@app.post("/admin/cloud/options")
def query_cloud_server_options(body: dict, request: Request):
    _cloud_settings_admin(request)
    from .cloud_resources import list_cloud_options
    from .cloud_settings import CloudSettingsRepository
    return _cloud_settings_call(lambda: {"options": list_cloud_options(
        CloudSettingsRepository().candidate(body), str(body.get("resource") or ""),
        vpc_id=str(body.get("vpc_id") or ""),
    )})


@app.post("/admin/cloud/settings")
def save_cloud_server_settings(body: dict, request: Request):
    user = _cloud_settings_admin(request)
    from .cloud_resources import validate_cloud_resources
    from .cloud_settings import CloudSettingsRepository
    def save():
        result = CloudSettingsRepository().save(body, validate_resources=validate_cloud_resources)
        _record_admin_operation("cloud_settings_saved", label="服务器配置",
                                detail=f"更新阿里云创建配置：{result['settings']['region_id']} / {result['settings']['instance_type']}",
                                owner_admin_id=int(user["id"]))
        return result
    return _cloud_settings_call(save)


@app.post("/admin/cloud/accounts/activate")
def activate_cloud_server_account(body: dict, request: Request):
    user = _cloud_settings_admin(request)
    from .cloud_resources import validate_cloud_resources
    from .cloud_settings import CloudSettingsRepository
    def activate():
        result = CloudSettingsRepository().activate(body, validate_resources=validate_cloud_resources)
        _record_admin_operation("cloud_account_activated", label="服务器配置",
                                detail=f"切换阿里云账号：{result['account_name']} / {result['settings']['region_id']}",
                                owner_admin_id=int(user["id"]))
        return result
    return _cloud_settings_call(activate)


@app.get("/admin/push/settings")
def get_admin_push_settings(request: Request):
    user = _request_admin(request)
    return {
        "push_config": _push_config_for_owner(user["id"]),
        "owner_admin_id": int(user["id"]),
    }


@app.post("/admin/push/settings")
def save_admin_push_settings(body: dict, request: Request):
    user = _request_admin(request)
    saved = _admin_auth.save_push_config(
        int(user["id"]), body.get("push_config") or {"push_actions": []}
    )
    _record_admin_operation(
        "push_settings_saved",
        label="推送设置",
        detail=f"管理员 {user['username']} 保存自己的推送配置",
        owner_admin_id=int(user["id"]),
    )
    return {**saved, "owner_admin_id": int(user["id"])}


@app.post("/admin/push/test")
def test_admin_push_settings(body: dict, request: Request):
    user = _request_admin(request)
    config = _admin_auth.normalize_push_config(
        body.get("push_config") or {"push_actions": []}
    )
    if not config["push_actions"]:
        raise HTTPException(400, "请至少启用一个推送渠道")
    from .models import AttemptResult
    from .notify import Notifier
    result = AttemptResult(
        job_id="push-test",
        task_id="设置中心测试",
        worker_id="test-worker",
        success=True,
        order_id="TEST-ORDER",
        reason="ok",
    )
    success = Notifier(config)._run(result, {
        "owner_admin_id": int(user["id"]),
        "task_id": "设置中心测试",
        "account_label": user["username"],
        "account_id": "test-account",
        "buyer_names": ["测试购买人"],
    }, config)
    return {"status": "ok" if success else "failed", "success": bool(success)}


@app.post("/admin/bhyg/settings")
def save_bhyg_runtime_settings(body: dict, request: Request):
    if _request_admin(request).get("role") != "super_admin":
        raise HTTPException(403, "全局运行参数仅超级管理员可以修改")
    from .config import save_bhyg_settings
    params = {}
    if "order_interval" in body:
        params["order_interval"] = float(body["order_interval"])
    if "after_sale_begin_delay" in body:
        params["after_sale_begin_delay"] = float(body["after_sale_begin_delay"])
    if "debug" in body:
        params["debug"] = bool(body["debug"])
    try:
        saved = save_bhyg_settings(params)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    _record_admin_operation("bhyg_settings_saved", label="抢票参数", detail="保存抢票参数或 DEBUG")
    if _bus:
        _bus.publish({"type": "bhyg_settings_saved", **saved})
    return saved


@app.get("/history/results")
def history_results(request: Request, worker_id: Optional[str] = None, limit: int = 50):
    if not _store:
        return []
    user = _request_admin(request)
    owner_filter = _owner_query_filter(user)
    # limit=50 是旧管理端固定值；服务端兼容为完整审计，已打开的旧页面无需强刷。
    requested_limit = None if int(limit) in (0, 50) else max(int(limit), 1)
    rows = _store.get_recent_audit_results(
        limit=requested_limit, owner_admin_id=owner_filter
    )
    scoped = _scope_history_rows(rows, user)
    return scoped if requested_limit is None else scoped[:requested_limit]


@app.get("/history/audit-attempts")
def history_audit_attempts(
    request: Request,
    limit: int = ADMIN_AUDIT_DEFAULT_ROWS,
):
    """返回有界的最近抢票生命周期，避免审计响应随历史永久增长。"""
    user = _request_admin(request)
    return _audit_snapshot_for_user(user, limit=limit)["results"]


def _audit_snapshot_for_user(
    user: dict,
    *,
    limit: int | None = ADMIN_AUDIT_DEFAULT_ROWS,
) -> dict[str, list[dict]]:
    """一次读取并缓存审计的两张关联视图，供审计、收益和订单鉴权复用。"""
    if not _store:
        return {"results": [], "applications": []}
    owner_filter = _owner_query_filter(user)
    bounded_limit = None if limit is None else max(1, min(int(limit or ADMIN_AUDIT_DEFAULT_ROWS), ADMIN_AUDIT_MAX_ROWS))
    owner_ids = None
    if owner_filter is None and user.get("role") != "super_admin":
        owner_ids = tuple(sorted(_visible_owner_ids_for(user) or ()))
        if not owner_ids:
            return {"results": [], "applications": []}

    def load():
        results = _store.get_audit_attempts(
            owner_admin_id=owner_filter,
            owner_admin_ids=owner_ids,
            limit=bounded_limit,
        )
        applications = _store.get_audit_applications(
            owner_admin_id=owner_filter,
            owner_admin_ids=owner_ids,
            limit=bounded_limit,
        )
        return {
            "results": _scope_history_rows(results, user)[:bounded_limit],
            "applications": _scope_history_rows(applications, user)[:bounded_limit],
        }

    return _read_cache.get(
        ("audit_snapshot", id(_store), _read_scope_key(user), bounded_limit),
        load,
        ttl=READ_CACHE_TTL_SECONDS,
    )


def _revenue_success_rows_for_user(user: dict) -> list[dict]:
    if not _store:
        return []
    scope = _read_scope_key(user)
    return _read_cache.get(
        ("revenue_success", id(_store), scope),
        lambda: _scope_history_rows(_store.get_revenue_success_rows(scope[-1]), user),
        ttl=15,
    )


@app.get("/history/audit-applications")
def history_audit_applications(
    request: Request,
    limit: int = ADMIN_AUDIT_DEFAULT_ROWS,
):
    """返回有界的最近申请事实，不以是否审核、分配或启动为前提。"""
    user = _request_admin(request)
    return _audit_snapshot_for_user(user, limit=limit)["applications"]


def _navigation_bootstrap_loaders(request: Request) -> dict[str, callable]:
    """构造按权限视角隔离的导航读取器，并在一次请求内复用公共快照。"""
    user = _request_admin(request)
    request_values: dict[str, object] = {}

    def once(key: str, loader):
        if key not in request_values:
            request_values[key] = loader()
        return request_values[key]

    def workers():
        return once("workers", lambda: list_workers(request))

    def accounts_summary():
        return once(
            "accounts_summary",
            lambda: _cached_read(
                "accounts_summary",
                user,
                lambda: _read_accounts_public(user, include_buyer_details=False),
            ),
        )

    def metrics():
        return once(
            "metrics",
            lambda: _cached_read(
                "metrics",
                user,
                lambda: _metrics_for_user(user, workers()),
            ),
        )

    def ticket_catalog():
        return once("ticket_catalog", lambda: admin_ticket_catalog(request))

    def management_users():
        return once(
            "management_users",
            lambda: _cached_read(
                "management_users",
                user,
                lambda: _admin_auth.management_users_for(user),
            ),
        )

    def owner_directory():
        return once(
            "owner_directory",
            lambda: _cached_read(
                "owner_directory",
                user,
                lambda: (
                    _admin_auth.list_users()
                    if user.get("role") == "super_admin"
                    else _admin_auth.owner_directory_for(user)
                ),
            ),
        )

    def core():
        return {
            "workers": workers(),
            "accounts": accounts_summary(),
            "metrics": metrics(),
        }

    def instances():
        return admin_public_tasks(request=request, limit=MAX_PUBLIC_TASKS)

    def settings():
        payload = {"push": get_admin_push_settings(request)}
        if user.get("role") == "super_admin":
            payload["bhyg"] = get_bhyg_runtime_settings(request)
        return payload

    def audit():
        return once(
            "audit",
            lambda: {
                "results": history_audit_attempts(request),
                "applications": history_audit_applications(request),
            },
        )

    def revenue():
        from .platform.xianyu import xianyu_cached_revenue_snapshot
        audit_payload = audit()
        return {
            "audit": audit_payload,
            **xianyu_cached_revenue_snapshot(request, audit=audit_payload),
        }

    def management():
        from .platform.xianyu import xianyu_management_snapshot
        xianyu = xianyu_management_snapshot(request)
        return {
            "users": management_users(),
            "invitation_code": _admin_auth.invitation_code_for(user).get("invitation_code", ""),
            "xianyu_session": xianyu["session"],
            "xianyu_sessions": xianyu["sessions"],
            "ticket_catalog": ticket_catalog(),
        }

    return {
        "core": core,
        "instances": instances,
        "settings": settings,
        "audit": audit,
        "revenue": revenue,
        "management": management,
        "adminUsers": owner_directory,
        "ticketCatalog": ticket_catalog,
    }


@app.get("/admin/navigation-bootstrap")
def admin_navigation_bootstrap(
    request: Request,
    parts: str = "",
    response: Response = None,
    revenue_cursor: str | None = None,
):
    """按当前页面所需部分合并返回实时数据，减少公网往返与重复请求。"""
    user = _request_admin(request)
    requested = list(dict.fromkeys(
        part.strip() for part in str(parts or "").split(",") if part.strip()
    ))
    loaders = _navigation_bootstrap_loaders(request)
    if revenue_cursor is not None and "revenue" in requested:
        from .platform.xianyu import xianyu_revenue_history_snapshot
        loaders["revenue"] = lambda: xianyu_revenue_history_snapshot(request, revenue_cursor)
    unknown = [part for part in requested if part not in loaders]
    if not requested or unknown:
        detail = f"未知导航数据部分: {', '.join(unknown)}" if unknown else "缺少导航数据部分"
        raise HTTPException(400, detail)
    privileged = set()
    if user.get("role") != "super_admin" and any(part in privileged for part in requested):
        raise HTTPException(403, "仅超级管理员可以读取管理系统数据")
    if response is not None:
        response.headers["Cache-Control"] = "no-store"
    covered_parts: list[str] = []
    if "management" in requested:
        covered_parts.extend(
            part for part in ("adminUsers", "ticketCatalog") if part in requested
        )
    if revenue_cursor is None and "revenue" in requested and "audit" in requested:
        covered_parts.append("audit")
    effective_requested = [part for part in requested if part not in covered_parts]
    return {
        "generated_at": time.time(),
        "parts": {part: loaders[part]() for part in effective_requested},
        "covered_parts": covered_parts,
    }


@app.get("/history/workers")
def history_workers(request: Request, worker_id: Optional[str] = None, limit: int = 50):
    if not _store:
        return []
    user = _request_admin(request)
    owner_filter = _owner_query_filter(user)
    query_limit = max(limit, 1)
    if owner_filter is None and user.get("role") != "super_admin":
        query_limit = max(query_limit * 10, 500)
    rows = _store.get_worker_events(
        worker_id, limit=query_limit, owner_admin_id=owner_filter
    )
    return _scope_history_rows(rows, user)[:limit]


@app.get("/history/operations")
def history_operations(request: Request, limit: int = 50):
    if not _store:
        return []
    user = _request_admin(request)
    owner_filter = _owner_query_filter(user)
    query_limit = max(limit, 1)
    if owner_filter is None and user.get("role") != "super_admin":
        query_limit = max(query_limit * 10, 500)
    rows = _store.get_operation_events(
        limit=query_limit, owner_admin_id=owner_filter
    )
    return _scope_history_rows(rows, user)[:limit]


# ═══════════════════════════════════════════
#  事件流 + WebSocket
# ═══════════════════════════════════════════

@app.get("/events")
def recent_events(request: Request, n: int = 100, since_seq: int = 0):
    """获取事件。since_seq > 0 时增量返回（只返回 seq > since_seq 的事件，Lua 服务端过滤）。"""
    if not _bus:
        return []
    if since_seq > 0:
        events = _bus.events_since(since_seq, n)
    else:
        events = _bus.recent_events(n)
    user = _request_admin(request)
    scope = None if user.get("role") == "super_admin" else _event_visibility_scope(user)
    return [event for event in events if _visible_event(event, user, scope)]


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    """事件驱动 WS：订阅 bus 事件流，实时推 delta。

    设计要点（前端「一刷新就断开、运行越久越久」的根因修复）：
    ① **并发检测断开**：旧实现从不读 socket，浏览器刷新丢弃旧连接后服务端协程不自知，会一直空转，
       每次刷新泄漏一个僵尸协程；积累后每 0.2s 各自拉一遍事件 → 拖垮事件循环、新连接被饿死。
       现起一个 receive 任务，客户端一断开立即结束本协程，杜绝僵尸累积。
    ② **阻塞读移出事件循环**：`recent_events`/`events_since` 在 RedisBus 下是阻塞调用（LRANGE+json），
       直接在协程里跑会卡住整个 loop；用 run_in_threadpool 丢到线程池。
    ③ **连接时回放最近 worker_log/worker_error**：刷新后日志面板不再空白（修「日志刷新即丢」）。
       仍只回放日志类事件、且有上限，不会把全部历史一次性灌给前端。
    游标用 bus 的单调 seq（InMemory 计数器 / Redis INCR），与墙钟无关，避免同 tick 同 ts 漏推/乱序。
    """
    from fastapi.concurrency import run_in_threadpool
    try:
        admin_user = _admin_auth.consume_ws_ticket(ws.query_params.get("ticket", ""))
    except HTTPException:
        await ws.close(code=4401, reason="unauthorized")
        return
    await ws.accept()
    if not _bus:
        await ws.close()
        return

    from .log_pages import LogSubscription
    subscription = LogSubscription(ws)
    # 连接时回放最近日志事件 + 记录最新 seq。
    # 先取最新 seq（只拉最后 1 条），再用 Lua 过滤只取日志类事件（不拉全量 400 条到 Python）。
    try:
        tail = await run_in_threadpool(_bus.recent_events, 1)
        last_seq = tail[-1].get("seq", 0) if tail else 0
    except Exception:
        last_seq = 0
    log.info("WS 客户端已连接 (last_seq=%d)", last_seq)
    # 回放：拉最近 400 条但只发日志类（Lua 在 Redis 内过滤，只返回匹配项，不传全量）
    try:
        if subscription.targeted:
            # 订阅客户端通过按实例分页接口读取历史，避免先推送全部实例。
            backlog = []
        elif hasattr(_bus, '_LUA_EVENTS_SINCE'):
            # Lua 过滤：只返回 worker_log / worker_error 类型的事件
            backlog = await run_in_threadpool(
                _bus._recent_events_filtered, 400,
                ("worker_log", "worker_error"))
        else:
            backlog = await run_in_threadpool(_bus.recent_events, 400)
            backlog = [ev for ev in backlog
                       if ev.get("type") in ("worker_log", "worker_error")]
        # 重连只补最新日志；旧日志仍可按 worker 从持久化接口查询。
        backlog_scope = None
        if backlog and admin_user.get("role") != "super_admin":
            backlog_scope = await run_in_threadpool(
                _event_visibility_scope,
                admin_user,
            )
        for ev in backlog[-WS_EVENT_BACKLOG_LIMIT:]:
            if _visible_event(ev, admin_user, backlog_scope):
                await ws.send_json(ev)
    except WebSocketDisconnect:
        return
    except Exception:
        return

    disconnected = asyncio.Event()
    watcher = asyncio.create_task(subscription.watch(disconnected))
    visibility_scope = None
    visibility_scope_at = 0.0
    try:
        while not disconnected.is_set():
            # Lua 脚本服务端过滤：无新事件时只传空列表（不传 1000 条 JSON），带宽近零
            # 单批严格限流；大量 Worker 同时回传时，管理端只需亚秒级刷新，
            # 不能让实时推送挤占首页和审批 API 的事件循环时间。
            new_events = await run_in_threadpool(
                _bus.events_since,
                last_seq,
                WS_EVENT_BATCH_SIZE,
            )
            # 游标消费完整批次，但只把最新少量事件交给浏览器。实例/账号状态
            # 另有定时快照兜底；这里优先保证管理端在日志洪峰下仍可操作。
            if new_events:
                last_seq = new_events[-1].get("seq", last_seq)
            if (
                admin_user.get("role") != "super_admin"
                and (
                    visibility_scope is None
                    or time.monotonic() - visibility_scope_at >= 5.0
                )
            ):
                visibility_scope = await run_in_threadpool(
                    _event_visibility_scope,
                    admin_user,
                )
                visibility_scope_at = time.monotonic()
            deliver_events = [
                ev for ev in new_events
                if (ev.get("type") != "worker_log" or subscription.accepts(ev))
                and _visible_event(ev, admin_user, visibility_scope)
            ]
            if subscription.targeted:
                # 实时日志不能挤掉状态通知。漏掉的普通行按数据库游标补齐。
                important = [ev for ev in deliver_events
                             if ev.get("type") != "worker_log" or ev.get("priority")]
                slots = max(0, WS_EVENT_DELIVERY_LIMIT - len(important))
                normal = [ev for ev in deliver_events
                          if ev.get("type") == "worker_log" and not ev.get("priority")]
                deliver_events = sorted(
                    important[-WS_EVENT_DELIVERY_LIMIT:] + (normal[-slots:] if slots else []),
                    key=lambda ev: ev.get("seq", 0),
                )
            else:
                deliver_events = deliver_events[-WS_EVENT_DELIVERY_LIMIT:]
            for ev in deliver_events:
                # ASGI 的 send 在底层 TCP 已失效时不一定立刻抛异常；接收任务才是
                # 可靠的断开信号。批量审批会瞬间产生数百条事件，若不在批次内
                # 检查，会继续向死连接写完整批次并触发 socket.send() 警告风暴。
                if disconnected.is_set():
                    break
                await ws.send_json(ev)
                # 某些 ASGI send 在缓冲区可写时会同步返回；主动让出一次，确保
                # receive 侦测任务能及时把 TCP 断开转换为 disconnected 信号。
                await asyncio.sleep(0)
                if disconnected.is_set():
                    break
            # 即使仍有积压也要退让，让首页/API 请求获得调度机会；
            # 空闲时降为每 0.5s 一轮，减少 Redis 调用。
            await asyncio.sleep(
                WS_EVENT_BUSY_INTERVAL if new_events else WS_EVENT_IDLE_INTERVAL
            )
    except WebSocketDisconnect:
        log.info("WS 客户端断开")
    except Exception as e:
        log.error("WS 异常: %s", e, exc_info=True)
    finally:
        watcher.cancel()
        try:
            await watcher
        except asyncio.CancelledError:
            pass


# ── 启动函数 ──

def start_api(host: str = "0.0.0.0", port: int = 8000):
    import uvicorn
    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="info",
        timeout_keep_alive=30,
        timeout_graceful_shutdown=8,
        backlog=4096,
    )
