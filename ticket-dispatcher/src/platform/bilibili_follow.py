"""B站关注目标的扫码识别与账号级关注操作。目标仅保存 UID 和昵称。"""
from __future__ import annotations

import asyncio
import threading
import time

import httpx
from fastapi import APIRouter, HTTPException, Request

from .bhyg_client import account_cookie_for_bhyg

router = APIRouter(prefix="/follow", tags=["bilibili"])
_qr_sessions: dict[str, dict] = {}
_guard = threading.Lock()
_following: set[str] = set()
_last_follow: dict[str, float] = {}


def _context(request):
    from .. import api
    return api._request_admin(request), api._store


def _uid(value) -> str:
    value = str(value or "").strip()
    if len(value) > 19 or not value.isascii() or not value.isdigit() or not 0 < int(value) < 2**63:
        raise HTTPException(400, "B站 UID 无效")
    return str(int(value))


@router.get("/targets")
def targets(request: Request):
    actor, store = _context(request)
    return {"targets": store.list_follow_targets(int(actor["id"]))}


@router.delete("/targets/{uid}")
def remove_target(uid: str, request: Request):
    actor, store = _context(request)
    store.delete_follow_target(int(actor["id"]), _uid(uid))
    return {"status": "ok"}


@router.post("/qr/gen")
async def generate_qr(request: Request):
    from .bilibili import qr_gen
    actor, _ = _context(request)
    try:
        result = await qr_gen()
    except (httpx.HTTPError, ValueError, TypeError):
        raise HTTPException(502, "二维码获取失败，请重试") from None
    if not result.get("qrcode_key") or not result.get("qr_data_url"):
        raise HTTPException(502, "二维码获取失败，请重试")
    with _guard:
        now = time.monotonic()
        for key in list(_qr_sessions):
            if _qr_sessions[key]["expires"] < now:
                del _qr_sessions[key]
        if len(_qr_sessions) >= 2000:
            raise HTTPException(429, "扫码请求过多，请稍后重试")
        _qr_sessions[result["qrcode_key"]] = {
            "owner": int(actor["id"]), "expires": now + 180, "busy": False,
        }
    return result


@router.post("/qr/poll")
async def poll_qr(body: dict, request: Request):
    from .bilibili import qr_poll, _UA
    actor, store = _context(request)
    key = str(body.get("qrcode_key") or "")
    with _guard:
        session = _qr_sessions.get(key)
        if not session or session["owner"] != int(actor["id"]):
            raise HTTPException(404, "二维码不存在，请重新生成")
        if session["expires"] < time.monotonic():
            _qr_sessions.pop(key, None)
            return {"status": 86038, "message": "二维码已过期，请重新生成"}
        if session["busy"]:
            return {"status": 86101, "message": "正在确认登录"}
        session["busy"] = True
    try:
        result = await qr_poll({"qrcode_key": key})
        status = result.get("status")
        if status != 0:
            return {"status": status, "message": result.get("message", "")}
        # 在服务端读取扫码账号身份；凭证不保存到号池，也不返回前端。
        cookies = result.get("cookie") or {}
        if not cookies.get("SESSDATA"):
            raise HTTPException(502, "未获取到登录信息，请重新扫码")
        async with httpx.AsyncClient(timeout=10, headers={"User-Agent": _UA}, cookies=cookies) as client:
            response = await client.get(
                "https://api.bilibili.com/x/web-interface/nav",
            )
            response.raise_for_status()
            payload = response.json()
        nav = payload.get("data") or {}
        if payload.get("code") != 0 or not nav.get("isLogin"):
            raise HTTPException(502, "扫码账号身份验证失败，请重新扫码")
        target = store.save_follow_target(
            int(actor["id"]), _uid(nav.get("mid")), str(nav.get("uname") or "")[:100],
        )
        with _guard:
            _qr_sessions.pop(key, None)
        return {"status": 0, "target": target}
    except (httpx.HTTPError, ValueError, TypeError):
        raise HTTPException(502, "扫码状态查询失败，请重新生成二维码") from None
    finally:
        with _guard:
            if key in _qr_sessions:
                _qr_sessions[key]["busy"] = False


@router.post("/execute")
async def execute_follow(body: dict, request: Request):
    from .bilibili import _get_account, _csrf, _UA
    actor, store = _context(request)
    account_id = str(body.get("account_id") or "").strip()
    target_uid = _uid(body.get("target_uid"))
    # 每次写操作重新核验归属，不能用团队只读权限执行关注。
    account = _get_account(account_id, request)
    if not any(item["uid"] == target_uid for item in store.list_follow_targets(int(actor["id"]))):
        raise HTTPException(404, "关注目标不存在，请重新扫码添加")
    own_uid = str(account.uid or (account.cookie or {}).get("DedeUserID") or "")
    if own_uid == target_uid:
        return {"status": "skipped", "message": "已跳过自己"}
    csrf = _csrf(account)
    if not csrf:
        return {"status": "failed", "message": "缺少登录验证信息，请重新扫码登录此账号"}
    # 同一 B站身份串行处理，避免多标签重复提交和瞬间密集请求。
    source_key = own_uid or account_id
    with _guard:
        if source_key in _following:
            raise HTTPException(409, "该账号正在执行关注，请稍后重试")
        _following.add(source_key)
        delay = max(0, _last_follow.get(source_key, 0) + 1 - time.monotonic())
    try:
        if delay:
            await asyncio.sleep(delay)
        headers = {
            "User-Agent": _UA, "Origin": "https://space.bilibili.com",
            "Referer": f"https://space.bilibili.com/{target_uid}/",
        }
        async with httpx.AsyncClient(timeout=10, headers=headers, cookies=account_cookie_for_bhyg(account)) as client:
            response = await client.post(
                "https://api.bilibili.com/x/relation/modify",
                data={"fid": target_uid, "act": 1, "re_src": 11, "csrf": csrf},
            )
            response.raise_for_status()
            payload = response.json()
        success = payload.get("code") == 0
        message = "关注成功" if success else str(payload.get("message") or payload.get("msg") or "关注失败")[:300]
        if not success and payload.get("code") in {-101, -111}:
            message = "登录信息已失效，请重新扫码登录此账号"
        store.record_operation(
            "bilibili_follow", label=account.username or account_id,
            detail=f"目标 UID {target_uid}：{message}", owner_admin_id=int(actor["id"]),
        )
        return {"status": "success" if success else "failed", "message": message}
    except (httpx.HTTPError, ValueError, TypeError):
        return {"status": "failed", "message": "B站请求未确认成功，请稍后检查或重试"}
    finally:
        with _guard:
            _following.discard(source_key)
            _last_follow[source_key] = time.monotonic()
            if len(_last_follow) > 5000:
                cutoff = time.monotonic() - 60
                for key in list(_last_follow):
                    if _last_follow[key] < cutoff:
                        del _last_follow[key]
