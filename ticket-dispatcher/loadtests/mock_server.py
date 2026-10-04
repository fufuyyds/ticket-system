"""隔离压测服务：运行生产 FastAPI 代码，只替换外部 B 站/极验 I/O。"""
from __future__ import annotations

import asyncio
import itertools
import os
import re
import time
from urllib.parse import urlparse

from .safety import assert_isolated_config


if os.environ.get("LOAD_TEST_ALLOW_MOCKS") != "1":
    raise RuntimeError("必须显式设置 LOAD_TEST_ALLOW_MOCKS=1 才能启动压测替身")

CONFIG_DIR = assert_isolated_config(os.environ.get("TICKET_DISPATCHER_CONFIG_DIR", ""))
MOCK_DELAY = max(0.0, float(os.environ.get("LOAD_TEST_UPSTREAM_DELAY", "0.08")))

# 先创建主 app，再加载平台扩展，与 main.py api 的注册顺序一致。
from src import api as api_mod  # noqa: E402
from src.platform import bilibili as _bilibili  # noqa: E402,F401
from src.platform import xianyu as _xianyu  # noqa: E402,F401


_qr_sequence = itertools.count()


class MockCookies(dict):
    """满足生产 Cookie 提取代码所需的最小接口。"""


class MockResponse:
    def __init__(self, payload=None, *, cookies=None, text="", status_code=200, url=""):
        self._payload = payload or {}
        self.cookies = MockCookies(cookies or {})
        self.text = text
        self.status_code = status_code
        self.url = url
        self.headers = {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"mock upstream HTTP {self.status_code}")


def _cookie_uid(headers: dict | None) -> int:
    raw = str((headers or {}).get("Cookie") or (headers or {}).get("cookie") or "")
    match = re.search(r"DedeUserID=([^;]+)", raw)
    try:
        return int(match.group(1)) if match else 900_000_000
    except ValueError:
        return 900_000_000


def _phone_for_uid(uid: int) -> str:
    return f"139{max(0, uid - 900_000_000) % 100_000_000:08d}"


def _masked_phone(uid: int) -> str:
    phone = _phone_for_uid(uid)
    return f"{phone[:3]}****{phone[-4:]}"


def _uid_from_phone(phone: str) -> int:
    digits = re.sub(r"\D", "", str(phone or ""))
    suffix = int(digits[-8:] or 0)
    return 900_000_000 + suffix


def _login_cookies(uid: int) -> dict[str, str]:
    return {
        "SESSDATA": f"mock-sess-{uid}",
        "bili_jct": f"mock-csrf-{uid}",
        "DedeUserID": str(uid),
    }


def _event_payload() -> dict:
    return {
        "code": 0,
        "data": {
            "name": "压测专用活动",
            "venue_name": "隔离测试场馆",
            "city_name": "上海",
            "hotProject": False,
            "id_bind": 1,
            "project_type": 1,
            "screen_list": [{
                "id": 10,
                "name": "压测场次",
                "sale_flag": {"number": 1},
                "sale_start": "2099-08-12 10:00:00",
                "ticket_list": [{
                    "id": 101,
                    "desc": "压测票档",
                    "price": 12800,
                    "sale_flag": {"number": 1},
                    "static_limit": {"num": 2},
                    "clickable": True,
                    "sale_start": "2099-08-12 10:00:00",
                }],
            }],
        },
    }


def _mock_request(
    method: str,
    url: str,
    *,
    headers=None,
    params=None,
    data=None,
    json=None,
    do_sleep: bool = True,
):
    if do_sleep:
        time.sleep(MOCK_DELAY)
    path = urlparse(url).path
    uid = _cookie_uid(headers)
    if path.endswith("/x/passport-login/captcha"):
        return MockResponse({
            "code": 0,
            "data": {"type": "geetest", "token": "mock-captcha-token", "geetest": {
                "gt": "mock-gt", "challenge": "mock-challenge",
            }},
        }, url=url)
    if path.endswith("/x/passport-login/web/sms/send"):
        phone = str((data or {}).get("tel") or "13900000000")
        return MockResponse({"code": 0, "data": {"captcha_key": f"mock-key-{phone}"}}, url=url)
    if path.endswith("/x/passport-login/web/login/sms"):
        uid = _uid_from_phone(str((data or {}).get("tel") or ""))
        return MockResponse(
            {"code": 0, "data": {"status": 0, "message": "ok"}},
            cookies=_login_cookies(uid),
            url=url,
        )
    if path.endswith("/x/passport-login/web/qrcode/generate"):
        index = next(_qr_sequence)
        key = f"mock-qr-{index:08d}"
        return MockResponse({"code": 0, "data": {
            "qrcode_key": key, "url": f"https://mock.invalid/qr/{key}",
        }}, url=url)
    if path.endswith("/x/passport-login/web/qrcode/poll"):
        key = str((params or {}).get("qrcode_key") or "mock-qr-0")
        match = re.search(r"(\d+)$", key)
        uid = 950_000_000 + (int(match.group(1)) if match else 0)
        return MockResponse(
            {"code": 0, "data": {"code": 0, "message": "", "mid": uid}},
            cookies=_login_cookies(uid),
            url=url,
        )
    if path.endswith("/x/safecenter/user/info"):
        return MockResponse({"code": 0, "data": {"account_info": {
            "bind_tel": True, "hide_tel": _masked_phone(uid),
        }}}, url=url)
    if path.endswith("/x/web-interface/nav"):
        return MockResponse({"code": 0, "data": {
            "isLogin": True,
            "mid": uid,
            "uname": f"压测用户{uid}",
            "vipStatus": 1,
            "vipType": 2,
            "vipDueDate": 4_102_444_800_000,
            "vip_label": {"text": "年度大会员"},
            "level_info": {"current_level": 6},
        }}, url=url)
    if path.endswith("/api/ticket/buyer/list"):
        phone = _phone_for_uid(uid)
        return MockResponse({"code": 0, "data": {"list": [{
            "id": 1,
            "name": f"购票人{uid}",
            "tel": phone,
            "personal_id": "310101199001011234",
            "id_type": 0,
            "uid": str(uid),
        }]}}, url=url)
    if path.endswith("/api/ticket/project/getV2") or path.endswith("/api/ticket/project/infoByDate"):
        return MockResponse(_event_payload(), url=url)
    if "gt4.js" in url:
        return MockResponse(text="window.initGeetest4=function(){};", url=url)
    if "static/tools/gt.js" in url:
        return MockResponse(text="window.initGeetest=function(){};", url=url)
    return MockResponse({"code": 0, "data": {}}, url=url)


class MockClient:
    def __init__(self, *args, headers=None, **kwargs):
        self.headers = dict(headers or {})
        self.cookies = MockCookies()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def close(self):
        return None

    def get(self, url, **kwargs):
        merged = {**self.headers, **dict(kwargs.pop("headers", {}) or {})}
        response = _mock_request("GET", url, headers=merged, **kwargs)
        self.cookies.update(response.cookies)
        return response

    def post(self, url, **kwargs):
        merged = {**self.headers, **dict(kwargs.pop("headers", {}) or {})}
        response = _mock_request("POST", url, headers=merged, **kwargs)
        self.cookies.update(response.cookies)
        return response


class MockAsyncClient(MockClient):
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def get(self, url, **kwargs):
        await asyncio.sleep(MOCK_DELAY)
        merged = {**self.headers, **dict(kwargs.pop("headers", {}) or {})}
        response = _mock_request(
            "GET", url, headers=merged, do_sleep=False, **kwargs
        )
        self.cookies.update(response.cookies)
        return response

    async def post(self, url, **kwargs):
        await asyncio.sleep(MOCK_DELAY)
        merged = {**self.headers, **dict(kwargs.pop("headers", {}) or {})}
        response = _mock_request(
            "POST", url, headers=merged, do_sleep=False, **kwargs
        )
        self.cookies.update(response.cookies)
        return response


def _module_get(url, **kwargs):
    return _mock_request("GET", url, **kwargs)


def _module_post(url, **kwargs):
    return _mock_request("POST", url, **kwargs)


import httpx  # noqa: E402

httpx.Client = MockClient
httpx.AsyncClient = MockAsyncClient
httpx.get = _module_get
httpx.post = _module_post

# 管理员登录仍执行真实密码校验、会话落库和一次性 lot 防重；只替换极验外呼。
api_mod._admin_auth._verify_geetest_override = lambda _scene, _fields: True

app = api_mod.app
