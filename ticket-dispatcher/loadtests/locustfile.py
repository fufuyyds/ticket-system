"""Locust 双端业务压测：精确的用户端与管理员端人数模型。"""
from __future__ import annotations

import itertools
import json
import os
import random
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import gevent
from locust import HttpUser, between, events, task
from locust.exception import StopUser


MANIFEST_PATH = Path(os.environ.get("LOADTEST_MANIFEST", ""))
if not MANIFEST_PATH.is_file():
    raise RuntimeError("必须通过 LOADTEST_MANIFEST 指定压测数据清单")
MANIFEST = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
PUBLIC_COUNT = int(os.environ.get("LOADTEST_PUBLIC_USERS", "500"))
ADMIN_COUNT = int(os.environ.get("LOADTEST_ADMIN_USERS", "20"))
UPSTREAM_MODE = os.environ.get("LOADTEST_UPSTREAM_MODE", "mock").strip().lower()
ENABLE_WS = os.environ.get("LOADTEST_ENABLE_WS", "1") == "1"
DIRECT_STATIC_MAP = os.environ.get("LOADTEST_DIRECT_STATIC_MAP", "0") == "1"
PUBLIC_LOGIN_SMS_PERCENT = max(
    0, min(100, int(os.environ.get("LOADTEST_SMS_PERCENT", "80")))
)
PUBLIC_OFFSET = int(os.environ.get("LOADTEST_PUBLIC_OFFSET", "0"))
ADMIN_OFFSET = int(os.environ.get("LOADTEST_ADMIN_OFFSET", "0"))

_public_indices = itertools.count(PUBLIC_OFFSET)
_admin_indices = itertools.count(ADMIN_OFFSET)
_asset_pattern = re.compile(r'''(?:src|href)=["']([^"']+)["']''')


def _ip_for(kind: str, index: int) -> str:
    # RFC 2544 基准测试网段；本机隔离服务只在 direct peer 为 loopback 时信任该头。
    base = 1 if kind == "public" else 128
    third = (base + index // 250) % 254
    fourth = 1 + index % 250
    return f"198.18.{third}.{fourth}"


def _json_request(user, method: str, path: str, *, name: str, validate=None, **kwargs):
    payload = None
    with user.client.request(
        method,
        path,
        name=name,
        catch_response=True,
        **kwargs,
    ) as response:
        if not 200 <= response.status_code < 300:
            detail = response.text[:240].replace("\n", " ")
            response.failure(f"HTTP {response.status_code}: {detail}")
            return None
        try:
            payload = response.json()
        except Exception as exc:  # noqa: BLE001
            response.failure(f"响应不是 JSON: {exc}")
            return None
        if validate:
            try:
                error = validate(payload)
            except Exception as exc:  # noqa: BLE001
                response.failure(f"响应契约校验异常: {exc}")
                return None
            if error:
                response.failure(str(error))
                return None
    return payload


def _load_page_and_assets(user, path: str, name: str) -> bool:
    with user.client.get(path, name=f"critical: {name} HTML", catch_response=True) as response:
        if response.status_code != 200:
            response.failure(f"页面 HTTP {response.status_code}")
            return False
        html = response.text
        if "<html" not in html.lower():
            response.failure("页面未返回 HTML")
            return False
    seen = set()
    for reference in _asset_pattern.findall(html):
        absolute = urljoin(path, reference)
        parsed = urlparse(absolute)
        if parsed.scheme or parsed.netloc:
            continue
        asset = parsed.path
        if asset in seen or "/assets/" not in asset:
            continue
        seen.add(asset)
        if DIRECT_STATIC_MAP:
            asset = asset.replace("/bilibili/assets/", "/public-assets/", 1)
            asset = asset.replace("/ticket-fufu/assets/", "/admin-assets/", 1)
        extension = Path(asset).suffix or "asset"
        with user.client.get(
            asset,
            name=f"critical: {name} static {extension}",
            catch_response=True,
        ) as response:
            if response.status_code != 200:
                response.failure(f"静态资源 HTTP {response.status_code}: {asset}")
            elif "text/html" in str(response.headers.get("Content-Type") or ""):
                response.failure(f"静态资源错误返回 HTML: {asset}")
    return True


def _project() -> dict:
    return MANIFEST["project"]


class PublicPortalUser(HttpUser):
    """用户端：进入页面、授权、登录、选票、申请、查询和修改。"""

    fixed_count = PUBLIC_COUNT
    wait_time = between(1.5, 4.0)

    def on_start(self):
        self.index = next(_public_indices)
        records = MANIFEST.get("public_users") or []
        if not records:
            raise StopUser()
        self.record = records[self.index % len(records)]
        self.client.headers.update({
            "X-Real-IP": _ip_for("public", self.index),
            "User-Agent": "ticket-dispatcher-loadtest/public-browser",
        })
        if not _load_page_and_assets(self, "/bilibili/login.html", "public portal"):
            raise StopUser()

        grant = _json_request(
            self,
            "POST",
            "/public/authorization/verify",
            name="critical: POST /public/authorization/verify",
            json={"code": self.record["authorization_code"]},
            validate=lambda data: None if data.get("authorization_token") else "缺少授权令牌",
        )
        if not grant:
            raise StopUser()
        self.authorization_token = grant["authorization_token"]
        self.grant_refreshed_at = time.monotonic()

        catalog = _json_request(
            self,
            "GET",
            "/public/ticket-catalog",
            name="critical: GET /public/ticket-catalog",
            validate=lambda data: None if data.get("tickets") else "票务目录为空",
        )
        if not catalog:
            raise StopUser()

        self.query_phone = None
        if UPSTREAM_MODE == "session":
            self.token = self.record["token"]
            self.account_id = self.record["account_id"]
            self.query_phone = self.record["phone"]
            self.buyers = [{"id": 1}]
        elif UPSTREAM_MODE == "mock":
            self._login_through_public_flow()
        else:
            raise StopUser()

        self._load_event()
        buyers = _json_request(
            self,
            "POST",
            "/public/bilibili/buyer/list",
            name="critical: POST /public/bilibili/buyer/list",
            json={"token": self.token},
            validate=lambda data: None if data.get("buyers") else "购买人列表为空",
        )
        if buyers:
            self.buyers = buyers["buyers"]
        self.task_id = ""
        self._submit_application()

    def _login_through_public_flow(self):
        if self.index % 100 < PUBLIC_LOGIN_SMS_PERCENT:
            captcha = _json_request(
                self,
                "POST",
                "/public/bilibili/sms/captcha",
                name="PUBLIC login: POST /public/bilibili/sms/captcha",
                json={"authorization_token": self.authorization_token},
            )
            if not captcha:
                raise StopUser()
            sent = _json_request(
                self,
                "POST",
                "/public/bilibili/sms/send",
                name="PUBLIC login: POST /public/bilibili/sms/send",
                json={
                    "phone": self.record["phone"],
                    "captcha_token": captcha.get("captcha_token"),
                    "challenge": "mock-challenge",
                    "validate": "mock-validate",
                    "seccode": "mock-validate|jordan",
                    "authorization_token": self.authorization_token,
                },
                validate=lambda data: None if data.get("sent") else "短信未发送",
            )
            if not sent:
                raise StopUser()
            login = _json_request(
                self,
                "POST",
                "/public/bilibili/sms/login",
                name="critical: POST /public/bilibili/sms/login",
                json={
                    "phone": self.record["phone"],
                    "code": "123456",
                    "captcha_key": sent["captcha_key"],
                    "authorization_token": self.authorization_token,
                },
                validate=lambda data: None if data.get("token") else "短信登录未签发会话",
            )
            self.query_phone = self.record["phone"]
        else:
            generated = _json_request(
                self,
                "POST",
                "/public/bilibili/qr/gen",
                name="PUBLIC login: POST /public/bilibili/qr/gen",
                json={"authorization_token": self.authorization_token},
                validate=lambda data: None if data.get("qrcode_key") else "缺少二维码 key",
            )
            if not generated:
                raise StopUser()
            login = _json_request(
                self,
                "POST",
                "/public/bilibili/qr/poll",
                name="critical: POST /public/bilibili/qr/poll",
                json={
                    "qrcode_key": generated["qrcode_key"],
                    "authorization_token": self.authorization_token,
                },
                validate=lambda data: None if data.get("token") else "扫码登录未签发会话",
            )
        if not login:
            raise StopUser()
        self.token = login["token"]
        self.account_id = login["account"]["account_id"]
        self.buyers = login.get("buyers") or []

    def _load_event(self):
        project = _project()
        return _json_request(
            self,
            "POST",
            "/public/bilibili/event/info",
            name="PUBLIC browse: POST /public/bilibili/event/info",
            json={"project_id": project["project_id"], "token": self.token},
            validate=lambda data: None if data.get("screens") else "活动没有可选场次",
        )

    def _application_payload(self) -> dict:
        project = _project()
        buyer_id = int((self.buyers or [{"id": 1}])[0].get("id") or 1)
        return {
            "token": self.token,
            "project_id": project["project_id"],
            "screen_id": project["screen_id"],
            "sku_id": project["sku_id"],
            "buyer_ids": [buyer_id],
            "count": 1,
            "id_bind": 1,
            "action": "rush",
            "xianyu_order_id": f"LT-PUBLIC-{self.index:08d}",
            "label": f"用户端压测申请 {self.index:08d}",
        }

    def _submit_application(self):
        payload = _json_request(
            self,
            "POST",
            "/public/tasks/submit",
            name="critical-write: POST /public/tasks/submit",
            json=self._application_payload(),
            validate=lambda data: None if (data.get("task") or {}).get("task_id") else "未返回申请 ID",
        )
        if not payload:
            raise StopUser()
        self.task_id = payload["task"]["task_id"]

    def _refresh_public_grant_if_needed(self):
        if time.monotonic() - self.grant_refreshed_at < 8 * 60:
            return
        grant = _json_request(
            self,
            "POST",
            "/public/authorization/verify",
            name="critical: POST /public/authorization/verify [renew]",
            json={"code": self.record["authorization_code"]},
            validate=lambda data: None if data.get("authorization_token") else "缺少续期授权令牌",
        )
        if grant:
            self.authorization_token = grant["authorization_token"]
            self.grant_refreshed_at = time.monotonic()

    @task(6)
    def my_applications(self):
        _json_request(
            self,
            "POST",
            "/public/tasks",
            name="PUBLIC task: POST /public/tasks",
            json={"token": self.token},
            validate=lambda data: None if "tasks" in data else "缺少 tasks 字段",
        )

    @task(4)
    def browse_event(self):
        self._load_event()

    @task(3)
    def query_by_phone(self):
        if not self.query_phone:
            self.my_applications()
            return
        _json_request(
            self,
            "POST",
            "/public/tasks/query",
            name="PUBLIC task: POST /public/tasks/query",
            json={"phone": self.query_phone},
            validate=lambda data: None if "tasks" in data else "缺少 tasks 字段",
        )

    @task(2)
    def update_application(self):
        if not self.query_phone or not self.task_id:
            self.my_applications()
            return
        self._refresh_public_grant_if_needed()
        body = {
            **self._application_payload(),
            "authorization_token": self.authorization_token,
            "phone": self.query_phone,
            "task_id": self.task_id,
            "label": f"用户端压测申请 {self.index:08d} 已修改",
        }
        _json_request(
            self,
            "POST",
            "/public/tasks/update",
            name="critical-write: POST /public/tasks/update",
            json=body,
            validate=lambda data: None if data.get("status") == "ok" else "更新申请失败",
        )

    @task(1)
    def refresh_catalog(self):
        _json_request(
            self,
            "GET",
            "/public/ticket-catalog",
            name="PUBLIC browse: GET /public/ticket-catalog",
        )


class AdminConsoleUser(HttpUser):
    """管理端：登录、在线租约、WS、各业务页读取及安全写操作。"""

    fixed_count = ADMIN_COUNT
    wait_time = between(1.0, 3.0)

    def on_start(self):
        self.index = next(_admin_indices)
        self.ws = None
        self.ws_greenlet = None
        records = MANIFEST.get("admins") or []
        if not records:
            raise StopUser()
        self.record = records[self.index % len(records)]
        self.client.headers.update({
            "X-Real-IP": _ip_for("admin", self.index),
            "User-Agent": "ticket-dispatcher-loadtest/admin-browser",
        })
        if not _load_page_and_assets(self, "/ticket-fufu/", "admin console"):
            raise StopUser()
        marker = f"{self.index}-{time.time_ns()}"
        login = _json_request(
            self,
            "POST",
            "/auth/login",
            name="critical: POST /auth/login",
            json={
                "email": self.record["email"],
                "password": self.record["password"],
                "remember_password": False,
                "geetest": {
                    "lot_number": f"load-login-{marker}",
                    "captcha_output": "mock-output",
                    "pass_token": "mock-pass",
                    "gen_time": str(int(time.time())),
                },
            },
            validate=lambda data: None if data.get("access_token") else "缺少 access token",
        )
        if not login:
            raise StopUser()
        self.access_token = login["access_token"]
        self.csrf_token = str(self.client.cookies.get("td_admin_csrf") or "")
        self.user = login["user"]
        self.client.headers["Authorization"] = f"Bearer {self.access_token}"
        self.presence_client_id = f"load-admin-tab-{self.index}-{time.time_ns()}"
        self.last_presence = 0.0
        self.last_refresh = time.monotonic()
        self._presence(True)
        _json_request(
            self,
            "GET",
            "/auth/me",
            name="ADMIN auth: GET /auth/me",
            validate=lambda data: None if data.get("id") else "管理员身份缺失",
        )
        self._open_websocket()
        self._navigation("core,instances")

    def _presence(self, active: bool):
        payload = _json_request(
            self,
            "POST",
            "/auth/presence",
            name="ADMIN realtime: POST /auth/presence",
            json={"client_id": self.presence_client_id, "active": active},
        )
        if payload is not None:
            self.last_presence = time.monotonic()

    def _refresh_if_needed(self):
        now = time.monotonic()
        if now - self.last_presence >= 10:
            self._presence(True)
        if now - self.last_refresh < 8 * 60:
            return
        refreshed = _json_request(
            self,
            "POST",
            "/auth/refresh",
            name="critical: POST /auth/refresh",
            headers={"X-CSRF-Token": self.csrf_token},
            json={},
            validate=lambda data: None if data.get("access_token") else "刷新未返回 access token",
        )
        if refreshed:
            self.access_token = refreshed["access_token"]
            self.csrf_token = str(
                self.client.cookies.get("td_admin_csrf") or self.csrf_token
            )
            self.client.headers["Authorization"] = f"Bearer {self.access_token}"
            self.last_refresh = now

    def _navigation(self, parts: str, *, name: str | None = None, headers=None):
        self._refresh_if_needed()
        return _json_request(
            self,
            "GET",
            f"/admin/navigation-bootstrap?parts={parts}",
            name=name or f"ADMIN nav: GET bootstrap [{parts}]",
            headers=headers,
            validate=lambda data: None if data.get("parts") else "导航快照为空",
        )

    def _open_websocket(self):
        if not ENABLE_WS:
            return
        ticket = _json_request(
            self,
            "POST",
            "/auth/ws-ticket",
            name="ADMIN realtime: POST /auth/ws-ticket",
            json={},
            validate=lambda data: None if data.get("ticket") else "缺少 WS ticket",
        )
        if not ticket:
            return
        started = time.perf_counter()
        error = None
        try:
            import websocket

            base = urlparse(self.environment.host)
            scheme = "wss" if base.scheme == "https" else "ws"
            ws_url = f"{scheme}://{base.netloc}/ws?ticket={ticket['ticket']}"
            self.ws = websocket.create_connection(
                ws_url,
                timeout=5,
                suppress_origin=True,
                http_proxy_host=None,
            )
            self.ws.settimeout(1)
            self.ws_greenlet = gevent.spawn(self._receive_ws)
        except Exception as exc:  # noqa: BLE001
            error = exc
            self.ws = None
        self.environment.events.request.fire(
            request_type="WS",
            name="critical: WS /ws connect",
            response_time=(time.perf_counter() - started) * 1000,
            response_length=0,
            exception=error,
            context={},
        )

    def _receive_ws(self):
        while self.ws is not None:
            try:
                message = self.ws.recv()
                if message is None:
                    return
            except Exception as exc:  # noqa: BLE001
                if exc.__class__.__name__ in {
                    "WebSocketTimeoutException",
                    "TimeoutError",
                }:
                    continue
                return

    @task(8)
    def console_and_instances(self):
        self._navigation("core,instances")

    @task(4)
    def accounts_and_catalog(self):
        self._refresh_if_needed()
        _json_request(self, "GET", "/accounts", name="ADMIN accounts: GET /accounts")
        _json_request(
            self,
            "GET",
            "/admin/ticket-catalog",
            name="ADMIN settings: GET /admin/ticket-catalog",
        )

    @task(3)
    def audit_page(self):
        self._navigation("audit")

    @task(3)
    def revenue_page(self):
        self._navigation("revenue")

    @task(2)
    def settings_page(self):
        self._navigation("settings")

    @task(2)
    def management_page(self):
        self._navigation("management,adminUsers,ticketCatalog")

    @task(2)
    def events_and_worker_history(self):
        self._refresh_if_needed()
        _json_request(self, "GET", "/events?n=100", name="ADMIN realtime: GET /events")
        _json_request(
            self,
            "GET",
            "/history/workers?limit=50",
            name="ADMIN audit: GET /history/workers",
        )

    @task(1)
    def create_and_reject_manual_application(self):
        self._refresh_if_needed()
        project = _project()
        unique = f"{self.index}-{time.time_ns()}"
        created = _json_request(
            self,
            "POST",
            "/admin/public-tasks/manual",
            name="critical-write: POST /admin/public-tasks/manual",
            json={
                "account_id": self.record["seed_account_id"],
                "project_id": project["project_id"],
                "screen_id": project["screen_id"],
                "sku_id": project["sku_id"],
                "buyer_ids": [1],
                "count": 1,
                "id_bind": 1,
                "xianyu_order_id": f"LT-ADMIN-{unique}",
                "label": f"管理端压测申请 {unique}",
            },
            validate=lambda data: None if (data.get("task") or {}).get("task_id") else "未返回手工申请 ID",
        )
        task_id = str(((created or {}).get("task") or {}).get("task_id") or "")
        if task_id:
            _json_request(
                self,
                "POST",
                f"/admin/public-tasks/{task_id}/reject",
                name="critical-write: POST /admin/public-tasks/:id/reject",
                json={"reason": "压测自动清理"},
                validate=lambda data: None if data.get("status") == "ok" else "拒绝申请失败",
            )

    @task(1)
    def super_admin_effective_perspective(self):
        if self.record["role"] != "super_admin":
            self.console_and_instances()
            return
        self._navigation(
            "core,instances",
            name="ADMIN perspective: bootstrap as level_one",
            headers={"X-Admin-Perspective": "level_one"},
        )

    def on_stop(self):
        try:
            self._presence(False)
        except Exception:  # noqa: BLE001
            pass
        if self.ws is not None:
            try:
                self.ws.close()
            except Exception:  # noqa: BLE001
                pass
            self.ws = None
        if self.ws_greenlet is not None:
            self.ws_greenlet.kill(block=False)
        try:
            _json_request(
                self,
                "POST",
                "/auth/logout",
                name="ADMIN auth: POST /auth/logout",
                headers={"X-CSRF-Token": self.csrf_token},
                json={},
            )
        except Exception:  # noqa: BLE001
            pass


@events.quitting.add_listener
def enforce_quality_gates(environment, **_kwargs):
    """Locust 进程级硬门禁，CI/编排脚本可直接使用退出码。"""
    total = environment.stats.total
    if total.num_requests <= 0:
        environment.process_exit_code = 2
        return
    max_fail_ratio = float(os.environ.get("LOADTEST_MAX_FAIL_RATIO", "0.01"))
    max_p95_ms = float(os.environ.get("LOADTEST_MAX_P95_MS", "3000"))
    max_p99_ms = float(os.environ.get("LOADTEST_MAX_P99_MS", "8000"))
    failed = total.fail_ratio > max_fail_ratio
    p95 = total.get_response_time_percentile(0.95) or 0
    p99 = total.get_response_time_percentile(0.99) or 0
    failed = failed or p95 > max_p95_ms or p99 > max_p99_ms

    critical_fail_ratio = float(os.environ.get("LOADTEST_CRITICAL_FAIL_RATIO", "0.001"))
    critical_p95_ms = float(os.environ.get("LOADTEST_CRITICAL_P95_MS", "2000"))
    write_p95_ms = float(os.environ.get("LOADTEST_WRITE_P95_MS", "5000"))
    for stat in environment.stats.entries.values():
        if stat.name.startswith("critical:"):
            failed = failed or stat.fail_ratio > critical_fail_ratio
            failed = failed or (stat.get_response_time_percentile(0.95) or 0) > critical_p95_ms
        elif stat.name.startswith("critical-write:"):
            failed = failed or stat.fail_ratio > max_fail_ratio
            failed = failed or (stat.get_response_time_percentile(0.95) or 0) > write_p95_ms
    if failed:
        environment.process_exit_code = 2
