"""CPP 用户端与管理端的独立路由。"""
from __future__ import annotations

import asyncio
import os
import re
import secrets
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from contextlib import asynccontextmanager

from fastapi import APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from src.paths import CPP_DASHBOARD_DIST
from src.public_auth_binding import grant_binding_cookie_name, request_grant_binding
from .repository import CppRepository
from .runtime import CppRuntimeError, CppTicketRuntime

@asynccontextmanager
async def _cpp_lifespan(_app):
    repository.backfill_demand_keys()
    yield


router = APIRouter(prefix="/cpp", tags=["cpp"], lifespan=_cpp_lifespan)
repository = CppRepository()
runtime = CppTicketRuntime()
for _restored_account in repository.accounts(None):
    runtime.restore_account(
        _restored_account["account_id"], _restored_account["phone"],
        _restored_account.get("login_method") or "restored",
        repository.account_session(_restored_account["account_id"]),
    )
_CPP_BINDING_COOKIE = "td_cpp_auth_binding"
_admin_sms_challenges: dict[str, tuple[int, float]] = {}
_admin_sms_lock = threading.RLock()


def _phone(value) -> str:
    phone = re.sub(r"\D", "", str(value or ""))
    if phone.startswith("86") and len(phone) == 13:
        phone = phone[2:]
    if not re.fullmatch(r"1[3-9]\d{9}", phone):
        raise HTTPException(400, "请输入正确的 11 位中国大陆手机号")
    return phone


def _admin(request: Request) -> dict:
    user = getattr(request.state, "admin_user", None)
    if not user:
        raise HTTPException(401, "请先登录管理端")
    return user


def _owner_ids(user: dict) -> set[int] | None:
    value = user.get("visible_owner_ids")
    if value is None and "visible_owner_ids" in user:
        return None
    if value is None:
        return {int(user["id"])}
    return {int(item) for item in value}


def _can_write(user: dict, owner_admin_id: int) -> bool:
    return user.get("role") == "super_admin" or int(user["id"]) == int(owner_admin_id)


def _event_id(value) -> str:
    event_id = str(value or "").strip()
    if not re.fullmatch(r"\d{1,20}", event_id) or int(event_id) <= 0:
        raise HTTPException(400, "请输入有效的 CPP 活动 ID")
    return event_id


def _catalog_name(value) -> str:
    display_name = str(value or "").strip()
    if not display_name:
        raise HTTPException(400, "请输入用户端显示名称")
    if len(display_name) > 80:
        raise HTTPException(400, "用户端显示名称不能超过 80 个字符")
    return display_name


def _catalog_super_admin(request: Request) -> dict:
    user = _admin(request)
    if user.get("role") != "super_admin":
        raise HTTPException(403, "仅超级管理员可以管理 CPP 用户端票务")
    return user


def _activity_key(value) -> str:
    # 旧 CPP 申请没有活动 ID，目录按完整活动名分组；有 ID 时始终只按 ID 匹配。
    key = str(value or "").strip()
    if not key or len(key) > 200 or key in {"all", "unassigned"}:
        raise HTTPException(400, "CPP 活动标识无效")
    return key


def _activity_preview(key: str) -> tuple[dict, dict]:
    from .activity_deletion import preview_for
    scope = repository.activity_deletion_scope(key)
    if not scope["tasks"] and not scope["catalog"]:
        raise HTTPException(404, "CPP 活动不存在或已删除")
    preview = preview_for(scope)
    running_accounts = [account_id for account_id in scope["accounts"] if runtime.has_running_process(account_id)]
    if running_accounts:
        preview["can_delete"] = False
        preview["blocked_tasks"] = sorted(set(preview["blocked_tasks"]) | {"正在执行的 CPP 进程"})
    return scope, preview


def _bilibili_marketplace_order_ids() -> set[str]:
    from src import api as api_module
    store = api_module.current_store()
    if not store:
        return set()
    orders = store.marketplace_order_ids()
    orders |= {str(task.get("xianyu_order_id") or (task.get("assign_body") or {}).get("xianyu_order_id") or "").strip() for task in api_module._public_task_snapshot()}
    return orders - {""}


@router.get("/admin/activities/{event_key:path}/deletion")
def admin_activity_deletion_preview(event_key: str, request: Request):
    _catalog_super_admin(request)
    return _activity_preview(_activity_key(event_key))[1]


@router.post("/admin/activities/{event_key:path}/delete")
def admin_delete_activity(event_key: str, body: dict, request: Request):
    user = _catalog_super_admin(request)
    key = _activity_key(event_key)
    from src.activity_deletion import ActivityChanged
    from src.platform.xianyu import _repository
    from src import api as api_module
    with repository._lock, runtime._lock:
        scope, preview = _activity_preview(key)
        if not preview["can_delete"]:
            raise HTTPException(409, "CPP 活动仍有执行中的任务或未释放的云服务器，请先停止任务并释放")
        protected_orders = _bilibili_marketplace_order_ids()
        try:
            scope = repository.delete_activity_records(key, str(body.get("confirmation_token") or ""))
        except ActivityChanged as exc:
            raise HTTPException(409, str(exc)) from exc
        order_ids = sorted(set(scope["marketplace_orders"]) - protected_orders)
        if order_ids:
            _repository().delete_activity_orders(order_ids)
        runtime.clear_idle_output(scope["exclusive_accounts"])
        repository.audit(int(user["id"]), str(user.get("username") or user["id"]), "activity_deleted", "activity", key, f"删除 CPP 活动信息，保留账号与购买人；申请 {scope['counts']['applications']} 条")
        api_module._read_cache.invalidate()
        if api_module._bus:
            api_module._bus.publish({"type": "cpp_activity_deleted", "event_key": key})
        return {"status": "ok", "event_key": key, "counts": scope["counts"], "task_ids": [task["task_id"] for task in scope["tasks"]], "accounts_preserved": True}


def _public_grant(body: dict, request: Request) -> dict:
    from src.api import _admin_auth
    token = str(body.get("authorization_token") or "").strip()
    binding = request_grant_binding(request.cookies, _CPP_BINDING_COOKIE, token)
    if not token or not binding:
        raise HTTPException(401, "CPP 授权已失效，请重新输入授权码")
    return _admin_auth.verify_client_grant(token, binding=binding)


def _public_session(body: dict) -> dict:
    session = repository.session(str(body.get("token") or ""))
    if not session:
        raise HTTPException(401, "CPP 登录状态已失效，请重新登录")
    return session


def _public_account(account: dict) -> dict:
    return {
        key: account.get(key)
        for key in (
            "account_id", "phone", "display_name", "login_method", "status", "buyers",
        )
    }


def _public_task_lookup_view(task: dict) -> dict:
    return {
        key: task.get(key)
        for key in (
            "task_id", "event_id", "event_name", "session_name", "ticket_name",
            "quantity", "buyers", "xianyu_order_id", "order_id", "status",
            "status_message", "created_at", "updated_at",
        )
    }


def _event_date(value) -> str:
    raw = str(value or "").strip()
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if match:
        return "-".join(match.groups())
    if raw.isdigit():
        timestamp = int(raw)
        if timestamp >= 1_000_000_000_000:
            timestamp /= 1000
        try:
            return datetime.fromtimestamp(timestamp, ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d")
        except (OverflowError, OSError, ValueError):
            pass
    return ""


def _public_lookup_task_context(body: dict) -> tuple[dict, dict]:
    phone = _phone(body.get("phone"))
    task = repository.task(str(body.get("task_id") or body.get("lookup_task_id") or "").strip())
    if not task:
        raise HTTPException(404, "CPP 抢票申请不存在")
    if str(task.get("phone") or "") != phone:
        raise HTTPException(403, "手机号与 CPP 抢票申请不匹配")
    account = repository.account(str(task.get("account_id") or ""))
    if not account:
        raise HTTPException(404, "CPP 登录账号不存在")
    return task, account


def _public_task_context(body: dict, request: Request | None = None) -> tuple[dict, dict]:
    token = str(body.get("token") or "").strip()
    if token:
        session = _public_session(body)
        grant = None
    else:
        grant = _public_grant(body, request)
        session = None
    task, account = _public_lookup_task_context(body)
    if session:
        if str(session.get("account_id") or "") != str(task.get("account_id") or ""):
            raise HTTPException(404, "CPP 抢票申请不存在")
    else:
        if int(grant["id"]) != int(task.get("owner_admin_id") or 0):
            raise HTTPException(404, "CPP 抢票申请不存在")
    return task, account


@router.get("/login.html", include_in_schema=False)
def cpp_login_page():
    path = os.path.join(CPP_DASHBOARD_DIST, "cpp.html")
    if not os.path.isfile(path):
        raise HTTPException(404, "CPP 用户端未构建")
    return FileResponse(path, headers={"Cache-Control": "no-store"})


@router.post("/public/authorization/verify")
def verify_authorization(body: dict, request: Request, response: Response):
    from src.api import _admin_auth, _public_client_id
    binding = secrets.token_urlsafe(32)
    grant = _admin_auth.issue_client_grant(
        str(body.get("code") or ""), client_id=_public_client_id(request), binding=binding,
    )
    forwarded_proto = str(request.headers.get("x-forwarded-proto") or "").lower()
    response.set_cookie(
        grant_binding_cookie_name(_CPP_BINDING_COOKIE, grant["authorization_token"]),
        binding, max_age=int(grant["expires_in"]), httponly=True,
        secure=request.url.scheme == "https" or forwarded_proto == "https",
        samesite="strict", path="/cpp/public/",
    )
    response.headers["Cache-Control"] = "no-store"
    return grant


def _bind_logged_in_account(
    owner_id: int,
    actor: str,
    phone: str,
    method: str,
    process_session,
    *,
    password: str = "",
) -> dict:
    profile = runtime.account_profile(process_session)
    account = repository.upsert_account(
        owner_id, phone, method, str(profile.get("display_name") or ""),
    )
    runtime.bind_account(process_session, account["account_id"])
    cookies = dict(getattr(process_session, "platform_cookies", {}) or {})
    if cookies:
        repository.set_account_session(account["account_id"], cookies)
    if method == "password" and password:
        repository.set_account_password(account["account_id"], password)
    buyers = runtime.account_buyers(process_session)
    if buyers is not None:
        repository.set_account_buyers(account["account_id"], buyers)
        account = repository.account(account["account_id"])
    repository.audit(owner_id, actor, "account_login", "account", account["account_id"], f"CPP {method} 登录成功")
    return account


def _finish_login(grant: dict, phone: str, method: str, process_session, *, password: str = "") -> dict:
    owner_id = int(grant["id"])
    account = _bind_logged_in_account(owner_id, phone, phone, method, process_session, password=password)
    token = repository.create_session(account)
    return {"status": "ok", "token": token, "account": account}


@router.post("/public/login/password")
def login_password(body: dict, request: Request):
    grant = _public_grant(body, request)
    phone = _phone(body.get("phone"))
    password = str(body.get("password") or "")
    if not password:
        raise HTTPException(400, "请输入密码")
    try:
        process_session = runtime.login_password(phone, password)
    except CppRuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _finish_login(grant, phone, "password", process_session, password=password)


@router.post("/public/login/sms/send")
def login_sms_send(body: dict, request: Request):
    _public_grant(body, request)
    phone = _phone(body.get("phone"))
    try:
        session = runtime.begin_sms(phone)
    except CppRuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "ok", "challenge_id": session.challenge_id, "message": "验证码已发送"}


@router.post("/public/login/sms/verify")
def login_sms_verify(body: dict, request: Request):
    grant = _public_grant(body, request)
    code = re.sub(r"\D", "", str(body.get("code") or ""))
    if not 4 <= len(code) <= 8:
        raise HTTPException(400, "请输入正确的短信验证码")
    try:
        session = runtime.finish_sms(str(body.get("challenge_id") or ""), code)
    except CppRuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _finish_login(grant, session.phone, "sms", session)


@router.post("/public/session")
def public_session(body: dict):
    session = _public_session(body)
    if str(session["account_id"]) not in runtime.active_account_ids():
        repository.set_account_status(str(session["account_id"]), "offline")
        repository.delete_session(str(body.get("token") or ""))
        raise HTTPException(401, "CPP 登录状态已失效，请重新登录")
    return {"account": _public_account(session)}


@router.post("/public/account/refresh")
def public_account_refresh(body: dict):
    session = _public_session(body)
    account_id = str(session["account_id"])
    try:
        buyers = runtime.refresh_account(account_id)
        profile = runtime.account_profile_by_id(account_id)
    except CppRuntimeError as exc:
        repository.set_account_status(account_id, "offline")
        raise HTTPException(409, str(exc)) from exc
    if buyers is not None:
        repository.set_account_buyers(account_id, buyers)
    if profile.get("display_name"):
        repository.set_account_display_name(account_id, profile["display_name"])
    repository.set_account_status(account_id, "online")
    return {"status": "ok", "account": _public_account(repository.account(account_id))}


@router.post("/public/logout")
def public_logout(body: dict):
    session = _public_session(body)
    runtime.close_account(session["account_id"])
    repository.set_account_session(session["account_id"], {})
    repository.set_account_status(session["account_id"], "offline")
    repository.delete_session(str(body.get("token") or ""))
    return {"status": "ok"}


@router.post("/public/tasks/submit")
def public_submit(body: dict):
    session = _public_session(body)
    xianyu_order_id = re.sub(r"\D", "", str(body.get("xianyu_order_id") or ""))
    if not xianyu_order_id:
        raise HTTPException(400, "请填写闲鱼订单号")
    body = {**body, "xianyu_order_id": xianyu_order_id}
    updated = repository.update_matching_task_order(session, body)
    if updated:
        repository.audit(
            session["owner_admin_id"], session["phone"], "task_order_updated",
            "task", updated["task_id"], "相同配置重新提交，仅更新闲鱼订单号",
        )
        return {
            "status": "ok", "created": False, "updated": True,
            "message": "已更新上一个抢票申请的闲鱼订单号", "task": updated,
        }
    try:
        task = repository.create_task(session, body)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "ok", "created": True, "updated": False, "task": task}


@router.post("/public/tasks")
def public_tasks(body: dict):
    session = _public_session(body)
    return {"tasks": repository.tasks({int(session["owner_admin_id"])}, session["account_id"])}


@router.post("/public/tasks/query")
def public_query_tasks(body: dict):
    phone = _phone(body.get("phone"))
    return {
        "tasks": [
            _public_task_lookup_view(task)
            for task in repository.tasks_by_phone(phone)
        ],
    }


@router.get("/public/ticket-catalog")
def public_ticket_catalog():
    return {
        "tickets": [
            {"project_id": item["project_id"], "display_name": item["display_name"]}
            for item in repository.catalog()
        ],
    }


@router.post("/public/events/{event_id}")
def public_event_info(event_id: str, body: dict, request: Request = None):
    normalized = _event_id(event_id)
    token = str(body.get("token") or "").strip()
    if token:
        account = _public_session(body)
    else:
        _, account = _public_lookup_task_context(body)
    try:
        result = runtime.event_info(normalized, {str(account["account_id"])})
    except CppRuntimeError as exc:
        cached = repository.event_from_tasks(normalized)
        if cached:
            result = cached
        else:
            raise HTTPException(409, str(exc)) from exc
    return {**result, "available_buyers": account.get("buyers") or []}


@router.post("/public/tasks/update")
def public_update_task(body: dict, request: Request = None):
    task, account = _public_task_context(body, request)
    if str(task.get("status") or "") in {"success", "rejected"}:
        raise HTTPException(409, "该 CPP 抢票申请已结束，请重新提交")
    if str(task.get("status") or "") == "starting":
        raise HTTPException(409, "CPP 抢票申请正在启动，请稍后再更新")
    xianyu_order_id = re.sub(r"\D", "", str(body.get("xianyu_order_id") or ""))
    if not xianyu_order_id:
        raise HTTPException(400, "请填写闲鱼订单号")
    event_id = _event_id(body.get("event_id") or task.get("event_id"))
    try:
        event = runtime.event_info(event_id, {str(account["account_id"])})
    except CppRuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    ticket_id = str(body.get("ticket_id") or "").strip()
    ticket = next(
        (
            item for item in (event.get("tickets") or [])
            if isinstance(item, dict) and str(item.get("ticket_id") or "") == ticket_id
        ),
        None,
    )
    if not ticket:
        raise HTTPException(400, "请选择有效的 CPP 票档")
    purchase_limit = max(1, min(6, int(ticket.get("purchase_limit") or 6)))
    realname_value = ticket.get("realname_auth")
    effective_realname = event.get("realname_auth") if realname_value is None else realname_value
    requires_buyer = effective_realname is not False
    selected_buyers = []
    if requires_buyer:
        available_buyers = {
            str(item.get("id") or ""): item
            for item in (account.get("buyers") or [])
            if isinstance(item, dict) and str(item.get("id") or "")
        }
        buyer_ids = [str(item) for item in (body.get("buyer_ids") or [])]
        selected_buyers = [available_buyers[item] for item in buyer_ids if item in available_buyers]
        if not buyer_ids or len(selected_buyers) != len(set(buyer_ids)):
            raise HTTPException(400, "请选择当前 CPP 账号的购买人")
        quantity = len(selected_buyers)
    else:
        try:
            quantity = int(body.get("quantity") or 1)
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, "请填写正确的购票张数") from exc
    if quantity < 1 or quantity > purchase_limit:
        raise HTTPException(400, f"该票档限购 {purchase_limit} 张")
    if str(task.get("status") or "") in {"starting", "running"}:
        runtime.stop_task_process(str(account["account_id"]))
    updated = repository.update_task_submission(task["task_id"], {
        "event_id": event_id,
        "event_name": str(event.get("name") or task.get("event_name") or event_id),
        "session_name": _event_date(ticket.get("event_start")) or str(task.get("session_name") or event.get("name") or event_id),
        "ticket_name": str(ticket.get("name") or ""),
        "quantity": quantity,
        "buyers": [item.get("name") for item in selected_buyers],
        "buyer_ids": buyer_ids if requires_buyer else [],
        "sale_time": str(ticket.get("sale_start") or ""),
        "expected_revenue_cents": 0,
        "xianyu_order_id": xianyu_order_id,
    })
    repository.audit(
        int(task["owner_admin_id"]),
        str(task.get("phone") or ""),
        "task_updated",
        "task",
        task["task_id"],
        "CPP 用户更新抢票申请",
    )
    return {"status": "ok", "message": "上号成功！", "task": _public_task_lookup_view(updated)}


@router.get("/admin/bootstrap")
def admin_bootstrap(request: Request):
    from src.api import _admin_auth
    user = _admin(request)
    owner_ids = _owner_ids(user)
    tasks = repository.tasks(owner_ids)
    audit_tasks = repository.audit_tasks(owner_ids)
    accounts = repository.accounts(owner_ids)
    active_account_ids = runtime.active_account_ids()
    owner_names = _admin_auth.owner_names({
        int(item["owner_admin_id"])
        for item in [*tasks, *audit_tasks, *accounts]
    })
    owner_names[int(user["id"])] = str(user.get("username") or owner_names.get(int(user["id"])) or "当前管理员")
    task_buyers: dict[str, list[dict]] = {}
    for task in tasks:
        task["owner_admin_name"] = owner_names.get(int(task["owner_admin_id"]), "已删除管理员")
        collected = task_buyers.setdefault(str(task["account_id"]), [])
        known = {str(item.get("name") or "") for item in collected}
        for index, name in enumerate(task.get("buyers") or []):
            normalized = str(name or "").strip()
            if normalized and normalized not in known:
                collected.append({"id": f"task-{task['task_id']}-{index}", "name": normalized, "tel": "", "personal_id": ""})
                known.add(normalized)
    for task in audit_tasks:
        task["owner_admin_name"] = owner_names.get(int(task["owner_admin_id"]), "已删除管理员")
    for account in accounts:
        account["status"] = "online" if str(account["account_id"]) in active_account_ids else "offline"
        account["owner_admin_name"] = owner_names.get(int(account["owner_admin_id"]), "已删除管理员")
        if not account.get("buyers"):
            account["buyers"] = task_buyers.get(str(account["account_id"]), [])
    return {
        "business": "cpp", "program": runtime.probe(), "tasks": tasks, "audit_tasks": audit_tasks,
        "accounts": accounts, "audits": repository.audits(owner_ids),
        "revenue": repository.revenue(owner_ids), "catalog": repository.catalog(),
        "summary": {
            "tasks": len(tasks), "pending": sum(item["status"] == "pending" for item in tasks),
            "running": sum(item["status"] == "running" for item in tasks),
            "success": sum(item["status"] == "success" for item in tasks), "accounts": len(accounts),
        },
    }


@router.post("/admin/accounts/login/password")
def admin_login_password(body: dict, request: Request):
    user = _admin(request)
    phone = _phone(body.get("phone"))
    password = str(body.get("password") or "")
    if not password:
        raise HTTPException(400, "请输入密码")
    try:
        process_session = runtime.login_password(phone, password)
    except CppRuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    account = _bind_logged_in_account(
        int(user["id"]), str(user.get("username") or user["id"]), phone, "password", process_session,
        password=password,
    )
    return {"status": "ok", "account": account}


@router.post("/admin/accounts/login/sms/send")
def admin_login_sms_send(body: dict, request: Request):
    user = _admin(request)
    phone = _phone(body.get("phone"))
    try:
        session = runtime.begin_sms(phone)
    except CppRuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    now = time.monotonic()
    with _admin_sms_lock:
        expired = [challenge_id for challenge_id, (_, created_at) in _admin_sms_challenges.items() if now - created_at >= 300]
        for challenge_id in expired:
            _admin_sms_challenges.pop(challenge_id, None)
        _admin_sms_challenges[session.challenge_id] = (int(user["id"]), now)
    return {"status": "ok", "challenge_id": session.challenge_id, "message": "验证码已发送"}


@router.post("/admin/accounts/login/sms/verify")
def admin_login_sms_verify(body: dict, request: Request):
    user = _admin(request)
    challenge_id = str(body.get("challenge_id") or "")
    code = re.sub(r"\D", "", str(body.get("code") or ""))
    if not 4 <= len(code) <= 8:
        raise HTTPException(400, "请输入正确的短信验证码")
    with _admin_sms_lock:
        challenge = _admin_sms_challenges.get(challenge_id)
        if not challenge or challenge[0] != int(user["id"]):
            raise HTTPException(404, "验证码会话不存在或已失效")
        _admin_sms_challenges.pop(challenge_id, None)
    try:
        session = runtime.finish_sms(challenge_id, code)
    except CppRuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    account = _bind_logged_in_account(
        int(user["id"]), str(user.get("username") or user["id"]), session.phone, "sms", session,
    )
    return {"status": "ok", "account": account}


def _account_for_write(account_id: str, request: Request) -> tuple[dict, dict]:
    user = _admin(request)
    account = repository.account(account_id)
    if not account or not _can_write(user, account["owner_admin_id"]):
        raise HTTPException(404, "CPP 账号不存在")
    return user, account


@router.post("/admin/accounts/{account_id}/refresh")
def admin_account_refresh(account_id: str, request: Request):
    user, account = _account_for_write(account_id, request)
    actor = str(user.get("username") or user["id"])
    renewed = False
    try:
        buyers = runtime.refresh_account(account_id)
    except CppRuntimeError as exc:
        password = repository.account_password(account_id) if account.get("login_method") == "password" else ""
        if password:
            try:
                process_session = runtime.login_password(account["phone"], password)
                runtime.bind_account(process_session, account_id)
                cookies = dict(getattr(process_session, "platform_cookies", {}) or {})
                if not cookies:
                    raise CppRuntimeError("CPP 自动登录未获得有效会话")
                repository.set_account_session(account_id, cookies)
                profile = runtime.account_profile(process_session)
                if profile.get("display_name"):
                    repository.set_account_display_name(account_id, profile["display_name"])
                buyers = runtime.account_buyers(process_session)
                renewed = True
            except CppRuntimeError as renew_exc:
                exc = CppRuntimeError(f"CPP 会话续期失败：{renew_exc}")
        if not renewed:
            message = str(exc)
            if account.get("login_method") == "password" and not password:
                message = "CPP 会话已失效，且该账号没有可续期的历史密码；请重新登录一次以启用后续自动刷新"
            repository.set_account_status(account_id, "offline")
            repository.audit(int(account["owner_admin_id"]), actor, "account_refresh_failed", "account", account_id, message)
            raise HTTPException(409, message) from exc
    if buyers is not None:
        repository.set_account_buyers(account_id, buyers)
    repository.set_account_status(account_id, "online")
    detail = "CPP 账号会话已自动续期" if renewed else "CPP 账号状态已刷新"
    repository.audit(int(account["owner_admin_id"]), actor, "account_refreshed", "account", account_id, detail)
    return {
        "status": "ok", "account": repository.account(account_id),
        "buyers_updated": buyers is not None, "session_renewed": renewed,
    }


@router.delete("/admin/accounts/{account_id}")
def admin_account_delete(account_id: str, request: Request):
    user, account = _account_for_write(account_id, request)
    actor = str(user.get("username") or user["id"])
    runtime.close_account(account_id)
    if not repository.delete_account(account_id):
        raise HTTPException(404, "CPP 账号不存在")
    repository.audit(int(account["owner_admin_id"]), actor, "account_deleted", "account", account_id, account["display_name"])
    return {"status": "ok", "account_id": account_id}


@router.get("/admin/events/{event_id}")
def admin_event_info(event_id: str, request: Request):
    user = _admin(request)
    normalized = _event_id(event_id)
    owner_ids = _owner_ids(user)
    try:
        return runtime.event_info(normalized, repository.account_ids(owner_ids))
    except CppRuntimeError as exc:
        cached = repository.event_from_tasks(normalized)
        if cached:
            return cached
        raise HTTPException(409, str(exc)) from exc


@router.get("/admin/ticket-catalog")
def admin_ticket_catalog(request: Request):
    _admin(request)
    return repository.catalog()


@router.post("/admin/ticket-catalog")
def create_ticket_catalog_item(body: dict, request: Request):
    actor = _catalog_super_admin(request)
    event_id = _event_id(body.get("project_id") or body.get("event_id"))
    display_name = _catalog_name(body.get("display_name"))
    created = repository.create_catalog_item(event_id, display_name, created_by=int(actor["id"]))
    if not created:
        raise HTTPException(409, "该 CPP 活动已添加")
    repository.audit(int(actor["id"]), str(actor.get("username") or actor["id"]), "catalog_created", "event", event_id, display_name)
    return created


@router.patch("/admin/ticket-catalog/{event_id}")
def rename_ticket_catalog_item(event_id: str, body: dict, request: Request):
    actor = _catalog_super_admin(request)
    normalized = _event_id(event_id)
    renamed = repository.rename_catalog_item(
        normalized,
        _catalog_name(body.get("display_name")),
        updated_by=int(actor["id"]),
    )
    if not renamed:
        raise HTTPException(404, "CPP 活动不存在")
    return renamed


@router.delete("/admin/ticket-catalog/{event_id}")
def delete_ticket_catalog_item(event_id: str, request: Request):
    _catalog_super_admin(request)
    normalized = _event_id(event_id)
    if not repository.remove_catalog_item(normalized):
        raise HTTPException(404, "CPP 活动不存在")
    return {"status": "ok", "project_id": normalized}


def _task_for_write(request: Request, task_id: str) -> tuple[dict, dict]:
    user = _admin(request)
    task = repository.task(task_id)
    if not task or not _can_write(user, task["owner_admin_id"]):
        raise HTTPException(404, "CPP 申请不存在")
    return user, task


def _run_task(task: dict, actor: str) -> None:
    try:
        message = runtime.execute_task(task["account_id"], task)
        repository.update_task(task["task_id"], "running", message or "cppticket 已启动")
        repository.audit(task["owner_admin_id"], actor, "task_started", "task", task["task_id"], "cppticket 1.0.9 已接管申请")
    except Exception as exc:
        repository.update_task(task["task_id"], "failed", str(exc))
        repository.audit(task["owner_admin_id"], actor, "task_failed", "task", task["task_id"], str(exc))


def _start_task(task: dict, actor: str) -> dict:
    """生产环境复用 B 站 ECS 生命周期；无云配置的测试/开发环境保留本地执行器。"""
    from .cloud_execution import cloud_enabled, start_task

    if cloud_enabled():
        try:
            return start_task(repository, runtime, task, actor)
        except CppRuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(500, f"创建 CPP 抢票服务器失败：{exc}") from exc
    updated = repository.update_task(task["task_id"], "starting", "正在拉起 cppticket 1.0.9")
    threading.Thread(target=_run_task, args=(updated, actor), daemon=True).start()
    return updated


@router.post("/admin/tasks/{task_id}/action")
def admin_task_action(
    task_id: str,
    body: dict,
    request: Request,
    response: Response = None,
):
    user, task = _task_for_write(request, task_id)
    action = str(body.get("action") or "")
    actor = str(user.get("username") or user.get("id"))
    from src.service_roles import split_enabled

    cloud = task.get("cloud") or {}
    if cloud.get("release_reason") == "job_success" and cloud.get("release_state") in {"pending", "retrying"}:
        raise HTTPException(409, "成功订单正在自动释放云服务器，请稍后刷新")
    if split_enabled() and action in {"approve", "start", "start_instance"}:
        # 登录由网站处理，云服务按本次任务读取最新的账号状态。
        account_id = task["account_id"]
        account = repository.account(account_id)
        if not account or not runtime.restore_account(
            account_id, account["phone"], account.get("login_method") or "restored",
            repository.account_session(account_id),
        ):
            raise HTTPException(409, "请先重新登录 CPP 账号")
    if action == "approve":
        updated = _start_task(task, actor)
    elif action == "reject":
        updated = repository.update_task(task_id, "rejected", str(body.get("reason") or "管理端已拒绝"))
    elif action == "start":
        updated = _start_task(task, actor)
    elif action == "stop_instance":
        from .cloud_execution import stop_instance

        try:
            updated = stop_instance(repository, task)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(500, f"停止 CPP 云实例失败：{exc}") from exc
    elif action == "start_instance":
        from .cloud_execution import start_instance

        try:
            updated = start_instance(repository, runtime, task, actor)
        except (ValueError, CppRuntimeError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(500, f"启动 CPP 云实例失败：{exc}") from exc
    elif action in {"stop", "release"}:
        if (task.get("cloud") or {}).get("instance_id"):
            from .cloud_execution import release_task

            try:
                updated = release_task(repository, task, reason="manual")
            except Exception as exc:
                raise HTTPException(500, f"释放 CPP 抢票服务器失败：{exc}") from exc
        else:
            # 释放任务执行资源不等于退出 CPP 账号；保留登录会话供后续重新派发。
            runtime.stop_task_process(task["account_id"])
            updated = repository.update_task(task_id, "stopped", "CPP 抢票服务器已释放")
        if action == "release":
            # CPP 控制台的“释放”语义是终止本次抢票并清除其卡片记录；
            # 放在服务端同一条操作中，避免浏览器刷新导致释放成功但删除请求遗漏。
            release_detail = str(updated.get("status_message") or "CPP 抢票服务器已释放")
            if not repository.remove_task(task_id):
                raise HTTPException(404, "CPP 申请不存在")
            repository.audit(
                task["owner_admin_id"], actor, "task_release_deleted", "task", task_id, release_detail,
            )
            return {"status": "ok", "task_id": task_id, "deleted": True}
    elif action == "success":
        updated = repository.update_task(task_id, "success", "订单已确认", str(body.get("order_id") or ""))
    else:
        raise HTTPException(400, "不支持的 CPP 申请操作")
    repository.audit(task["owner_admin_id"], actor, f"task_{action}", "task", task_id, updated["status_message"])
    accepted = updated.get("status") == "provision_queued" and action in {"approve", "start"}
    if accepted and response is not None:
        response.status_code = 202
    return {"status": "accepted" if accepted else "ok", "task": updated}


@router.delete("/admin/tasks/{task_id}")
def admin_delete_task(task_id: str, request: Request):
    """删除已结束或创建失败的 CPP 任务记录，不影响 CPP 登录账号或 B 站任何业务。"""
    user, task = _task_for_write(request, task_id)
    cloud = task.get("cloud") or {}
    terminal_statuses = {"success", "failed", "rejected", "terminated", "stopped", "provision_failed"}
    if task.get("status") not in terminal_statuses:
        raise HTTPException(409, "任务仍在进行中，请先停止任务或释放云服务器")
    if cloud.get("instance_id") and not cloud.get("released_at"):
        raise HTTPException(409, "云服务器尚未释放，请等待释放完成后再删除记录")
    if not repository.remove_task(task_id):
        raise HTTPException(404, "CPP 申请不存在")
    repository.audit(
        task["owner_admin_id"], str(user.get("username") or user.get("id")),
        "task_deleted", "task", task_id, "删除 CPP 抢票记录",
    )
    return {"status": "ok", "task_id": task_id}


@router.get("/admin/accounts/{account_id}/logs")
def admin_account_logs(account_id: str, request: Request):
    user = _admin(request)
    account = repository.account(account_id)
    visible = _owner_ids(user)
    if not account or (visible is not None and account["owner_admin_id"] not in visible):
        raise HTTPException(404, "CPP 账号不存在")
    # 云 Worker 仅在有人查看时推送 stdout；订阅和日志落库都限定为 CPP 任务。
    from src import api as api_module

    bus = api_module._bus
    recent_lines = []
    if bus:
        for task in repository.tasks(None, account_id=account_id, limit=50):
            worker_id = str(task.get("worker_id") or "")
            job_id = str(task.get("job_id") or "")
            if not worker_id:
                continue
            bus.mark_log_interest(worker_id, ttl=30)
            for event in bus.recent_events(500):
                if (
                    event.get("type") == "worker_log"
                    and str(event.get("worker_id") or "") == worker_id
                    and (not job_id or str(event.get("job_id") or "") == job_id)
                ):
                    recent_lines.extend(event.get("lines") or [])
            break
    cloud_lines = repository.account_logs(account_id, limit=1000)
    return {"lines": (cloud_lines + recent_lines + runtime.output(account_id))[-1000:]}


@router.get("/admin/tasks/{task_id}/logs")
def admin_task_logs(task_id: str, request: Request, limit: int = 300,
                    after_id: int | None = None, before_id: int | None = None):
    """按 CPP 任务隔离日志；卡片日志不再读取同账号的其他任务。"""
    user = _admin(request)
    task = repository.task(task_id)
    visible = _owner_ids(user)
    if not task or (visible is not None and task["owner_admin_id"] not in visible):
        raise HTTPException(404, "CPP 申请不存在")
    from src import api as api_module

    worker_id = str(task.get("worker_id") or "")
    if api_module._bus and worker_id and before_id is None:
        api_module._bus.mark_log_interest(worker_id, ttl=45)
    if (after_id is not None or before_id is not None) and (
        worker_id or task.get("status") not in {"starting", "queued", "running"}
    ):
        return repository.task_log_page(
            task_id, limit=limit, after_id=after_id, before_id=before_id,
        )
    lines = repository.task_logs(task_id, limit=1000)
    if not worker_id and task.get("status") in {"starting", "queued", "running"}:
        lines += runtime.output(task["account_id"])
    return {"lines": lines[-1000:]}


@router.websocket("/admin/logs/ws")
async def admin_worker_log_stream(websocket: WebSocket):
    """CPP 专属的实时黑盒日志流。

    只将 cpp-task- 任务对应云 Worker 的原始 ``worker_log`` 事件发给当前有权限的
    管理员。该流与 B 站控制台的 WebSocket 消费模型一致，但不读取或改变 B 站任务、
    日志、审批及 Worker 状态；HTTP 日志接口仅在浏览器断线后承担快照补偿。
    """
    from fastapi.concurrency import run_in_threadpool
    from src import api as api_module

    try:
        user = api_module._admin_auth.consume_ws_ticket(
            str(websocket.query_params.get("ticket") or "")
        )
    except HTTPException:
        await websocket.close(code=4401, reason="unauthorized")
        return
    await websocket.accept()
    bus = api_module._bus
    if not bus:
        await websocket.close(code=1013, reason="service unavailable")
        return

    visible_owners = _owner_ids(user)
    try:
        recent = await run_in_threadpool(bus.recent_events, 1)
        last_seq = int((recent[-1] if recent else {}).get("seq") or 0)
    except Exception:
        last_seq = 0

    disconnected = asyncio.Event()

    from src.log_pages import LogSubscription
    subscription = LogSubscription(websocket)
    watcher = asyncio.create_task(subscription.watch(disconnected))
    try:
        while not disconnected.is_set():
            if subscription.targeted and not subscription.worker_id:
                await asyncio.sleep(0.5)
                continue
            events = await run_in_threadpool(bus.events_since, last_seq, 1000)
            if events:
                last_seq = int(events[-1].get("seq") or last_seq)
            for event in events:
                if event.get("type") != "worker_log" or not subscription.accepts(event):
                    continue
                task_id = str(event.get("task_id") or "")
                if not task_id.startswith("cpp-task-"):
                    continue
                task = await run_in_threadpool(repository.task, task_id)
                if not task:
                    continue
                if visible_owners is not None and int(task["owner_admin_id"]) not in visible_owners:
                    continue
                await websocket.send_json({
                    "type": "cpp_worker_log",
                    "event_uid": event.get("event_uid"),
                    "line_ts": event.get("line_ts"),
                    "task_id": task_id,
                    "worker_id": str(event.get("worker_id") or task.get("worker_id") or ""),
                    "lines": list(event.get("lines") or []),
                    "ts": event.get("ts"),
                })
            try:
                await asyncio.wait_for(
                    disconnected.wait(),
                    timeout=0.2 if events else 0.5,
                )
            except TimeoutError:
                pass
    except WebSocketDisconnect:
        return
    except Exception:
        try:
            await websocket.close()
        except Exception:
            pass
    finally:
        watcher.cancel()
        try:
            await watcher
        except asyncio.CancelledError:
            pass
