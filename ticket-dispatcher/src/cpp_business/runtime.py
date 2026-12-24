"""cppticket 1.0.9 的提示驱动 Adapter。"""
from __future__ import annotations

import codecs
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import quote

import httpx

from src.driver._cppticket_interaction import choose_buyer_options, choose_ticket_option
from src.paths import CPP_RUNTIME_DIR, cppticket_binary, cppticket_privacy_blocker

_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))")


class CppRuntimeError(RuntimeError):
    pass


@dataclass
class CppProcessSession:
    challenge_id: str
    phone: str
    method: str
    process: subprocess.Popen | None
    workdir: str
    output: str = ""
    account_id: str = ""
    platform_cookies: dict[str, str] = field(default_factory=dict)
    lock: threading.RLock = field(default_factory=threading.RLock)
    changed: threading.Condition = field(init=False)

    def __post_init__(self):
        self.changed = threading.Condition(self.lock)


class CppTicketRuntime:
    """CPP 登录直连平台 API，仅在执行任务时驱动 cppticket 黑盒。"""

    FAILURE_MARKERS = ("登录失败", "密码错误", "验证码错误", "账号或密码", "请求失败", "操作失败")
    PLATFORM_ORIGIN = "https://www.allcpp.cn"
    PLATFORM_USER_ORIGIN = "https://user.allcpp.cn"
    PLATFORM_HEADERS = {
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
        "Origin": "https://cp.allcpp.cn",
        "Referer": "https://cp.allcpp.cn/",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/135 Safari/537.36",
    }

    def __init__(
        self,
        binary: str | None = None,
        runtime_root: str = CPP_RUNTIME_DIR,
        privacy_blocker: str | None = None,
    ):
        self.binary = binary or cppticket_binary()
        self.privacy_blocker = (
            cppticket_privacy_blocker()
            if privacy_blocker is None
            else privacy_blocker
        )
        self.runtime_root = runtime_root
        self._sessions: dict[str, CppProcessSession] = {}
        self._accounts: dict[str, CppProcessSession] = {}
        self._lock = threading.RLock()
        os.makedirs(runtime_root, exist_ok=True)

    def probe(self) -> dict:
        exists = os.path.isfile(self.binary)
        blocker_exists = bool(
            self.privacy_blocker and os.path.isfile(self.privacy_blocker)
        )
        return {
            "program": "cppticket", "version": "1.0.9", "binary": self.binary,
            "privacy_blocker": self.privacy_blocker,
            "available": (
                exists
                and os.path.getsize(self.binary) > 0
                and os.access(self.binary, os.X_OK)
                and blocker_exists
            ),
            "login_mode": "allcpp_api",
            "active_sessions": len(self.active_account_ids()),
        }

    def active_account_ids(self) -> set[str]:
        """返回当前服务进程中保有 ALLCPP 平台会话的账号。"""
        with self._lock:
            return {
                account_id for account_id, session in self._accounts.items()
                if session.platform_cookies.get("JSESSIONID")
            }

    def _start_process(self, session: CppProcessSession) -> None:
        if not os.path.isfile(self.binary):
            raise CppRuntimeError(f"cppticket 文件不存在：{self.binary}")
        if not os.access(self.binary, os.X_OK):
            raise CppRuntimeError(f"cppticket 核心不可执行：{self.binary}")
        if not self.privacy_blocker or not os.path.isfile(self.privacy_blocker):
            raise CppRuntimeError(
                f"cppticket 作者域名拦截库不存在：{self.privacy_blocker or '未配置'}"
            )
        os.makedirs(session.workdir, mode=0o700, exist_ok=True)
        config_path = os.path.join(session.workdir, "cpp_config.json")
        temporary_path = config_path + ".tmp"
        with open(temporary_path, "w", encoding="utf-8") as handle:
            json.dump({"cookies": session.platform_cookies}, handle, ensure_ascii=False)
        os.chmod(temporary_path, 0o600)
        os.replace(temporary_path, config_path)
        environment = os.environ.copy()
        inherited_preload = str(environment.get("LD_PRELOAD") or "").strip()
        environment["LD_PRELOAD"] = (
            f"{self.privacy_blocker}:{inherited_preload}"
            if inherited_preload
            else self.privacy_blocker
        )
        process = subprocess.Popen(
            [self.binary], cwd=session.workdir,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, bufsize=0, start_new_session=True,
            env=environment,
        )
        session.process = process
        session.output = ""
        threading.Thread(target=self._read_output, args=(session,), daemon=True).start()

    def _platform_session(
        self,
        phone: str,
        method: str,
        cookies: dict[str, str] | None = None,
    ) -> CppProcessSession:
        challenge_id = os.urandom(12).hex()
        workdir = os.path.join(self.runtime_root, challenge_id)
        session = CppProcessSession(
            challenge_id, phone, method, None, workdir,
            platform_cookies=dict(cookies or {}),
        )
        with self._lock:
            self._sessions[challenge_id] = session
        return session

    @staticmethod
    def _read_output(session: CppProcessSession) -> None:
        process = session.process
        if not process or not process.stdout:
            return
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        while True:
            data = process.stdout.read(1)
            if not data:
                break
            text = decoder.decode(data)
            if text:
                with session.changed:
                    session.output = (session.output + text)[-200_000:]
                    session.changed.notify_all()
        with session.changed:
            session.changed.notify_all()

    @staticmethod
    def _clean(value: str) -> str:
        return _ANSI.sub("", value).replace("\r", "")

    @staticmethod
    def _send(session: CppProcessSession, value: str) -> None:
        process = session.process
        if not process or process.poll() is not None or not process.stdin:
            raise CppRuntimeError("cppticket 进程已退出")
        process.stdin.write((str(value) + "\n").encode())
        process.stdin.flush()

    def _wait(self, session: CppProcessSession, markers: tuple[str, ...], timeout: float = 20, *, after: int = 0) -> str:
        deadline = time.monotonic() + timeout
        with session.changed:
            while True:
                current = self._clean(session.output[after:])
                if any(marker in current for marker in markers):
                    return current
                if not session.process or session.process.poll() is not None:
                    raise CppRuntimeError(current.strip()[-300:] or "cppticket 进程意外退出")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CppRuntimeError("等待 cppticket 响应超时")
                session.changed.wait(min(remaining, 0.25))

    def login_password(self, phone: str, password: str) -> CppProcessSession:
        cookies = self._platform_password_login(phone, password)
        if not cookies.get("JSESSIONID"):
            raise CppRuntimeError("CPP 手机号或密码登录失败")
        return self._platform_session(phone, "password", cookies)

    def begin_sms(self, phone: str) -> CppProcessSession:
        self._platform_sms_send(phone)
        session = self._platform_session(phone, "sms")
        threading.Thread(target=self._expire_challenge, args=(session,), daemon=True).start()
        return session

    def _expire_challenge(self, session: CppProcessSession) -> None:
        time.sleep(300)
        with self._lock:
            still_pending = self._sessions.get(session.challenge_id) is session and not session.account_id
        if still_pending:
            self.close(session)

    def finish_sms(self, challenge_id: str, code: str) -> CppProcessSession:
        with self._lock:
            session = self._sessions.get(challenge_id)
        if not session or session.method != "sms":
            raise CppRuntimeError("验证码会话不存在或已失效")
        session.platform_cookies = self._platform_sms_login(session.phone, code)
        if not session.platform_cookies.get("JSESSIONID"):
            self.close(session)
            raise CppRuntimeError("CPP 手机验证码登录失败")
        return session

    def bind_account(self, session: CppProcessSession, account_id: str) -> None:
        session.account_id = account_id
        with self._lock:
            previous = self._accounts.get(account_id)
            self._accounts[account_id] = session
        if previous and previous is not session:
            self.close(previous)

    def restore_account(self, account_id: str, phone: str, method: str, cookies: dict[str, str]) -> bool:
        """从 CPP 专用密文恢复平台会话；不启动黑盒进程。"""
        if not dict(cookies or {}).get("JSESSIONID"):
            return False
        session = self._platform_session(str(phone), str(method or "restored"), dict(cookies))
        self.bind_account(session, str(account_id))
        return True

    @classmethod
    def _platform_password_login(cls, phone: str, password: str) -> dict[str, str]:
        """同步取得 ALLCPP 会话，仅保存在当前 API 进程内存中。"""
        body = (
            f"account={quote(phone, safe='')}&password={quote(password, safe='')}"
            "&phoneAccountBindToken=undefined&thirdAccountBindToken=undefined"
        )
        try:
            response = httpx.post(
                f"{cls.PLATFORM_USER_ORIGIN}/api/login/normal",
                content=body,
                headers=cls.PLATFORM_HEADERS,
                timeout=15,
                follow_redirects=False,
            )
            response.raise_for_status()
        except (httpx.HTTPError, ValueError):
            return {}
        cookies = {name: value for name, value in response.cookies.items()}
        return cookies if cookies.get("JSESSIONID") else {}

    @classmethod
    def _platform_sms_send(cls, phone: str) -> None:
        """直接调用 ALLCPP 网页端验证码接口。"""
        sign = hashlib.md5(f"{phone}sms".encode()).hexdigest()
        try:
            response = httpx.get(
                f"{cls.PLATFORM_USER_ORIGIN}/api/code/phone/web",
                params={"country": "86", "phone": phone, "sign": sign},
                headers=cls.PLATFORM_HEADERS,
                timeout=15,
                follow_redirects=False,
            )
            response.raise_for_status()
            if not str(response.text or "").strip().upper().startswith("SUCCESS"):
                raise CppRuntimeError("CPP 验证码发送失败")
        except CppRuntimeError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise CppRuntimeError("CPP 验证码发送失败") from exc

    @classmethod
    def _platform_sms_login(cls, phone: str, code: str) -> dict[str, str]:
        body = (
            f"country=86&phone={quote(phone, safe='')}&phoneCode={quote(code, safe='')}"
            "&phoneAccountBindToken=undefined&thirdAccountBindToken=undefined"
        )
        try:
            response = httpx.post(
                f"{cls.PLATFORM_USER_ORIGIN}/api/login/phone/code",
                content=body,
                headers=cls.PLATFORM_HEADERS,
                timeout=15,
                follow_redirects=False,
            )
            response.raise_for_status()
        except (httpx.HTTPError, ValueError):
            return {}
        cookies = {name: value for name, value in response.cookies.items()}
        return cookies if cookies.get("JSESSIONID") else {}

    @staticmethod
    def _ticket_name(ticket: dict) -> str:
        return str(
            ticket.get("ticketName")
            or ticket.get("ticket_name")
            or ticket.get("name")
            or ""
        ).strip()

    @classmethod
    def _event_view(cls, event_id: str, payload: dict) -> dict:
        result = payload.get("result") or payload.get("data") or payload
        if not isinstance(result, dict):
            return {}
        ticket_main = result.get("ticketMain") or result.get("event") or {}
        if not isinstance(ticket_main, dict):
            ticket_main = {}
        tickets = result.get("ticketTypeList") or result.get("tickets") or []
        if not isinstance(tickets, list):
            tickets = []
        name = str(
            ticket_main.get("eventName")
            or ticket_main.get("name")
            or result.get("eventName")
            or result.get("name")
            or ""
        ).strip()
        if not name:
            return {}

        def first_present(ticket: dict, *keys: str, default=None):
            for key in keys:
                value = ticket.get(key)
                if value is not None and value != "":
                    return value
            return default

        def normalized_bool(value) -> bool:
            if isinstance(value, str):
                return value.strip().lower() in {"1", "true", "yes", "on"}
            return bool(value)

        ticket_realname_values = [
            normalized_bool(first_present(ticket, "realnameAuth", "realNameAuth"))
            for ticket in tickets
            if isinstance(ticket, dict)
            and first_present(ticket, "realnameAuth", "realNameAuth") is not None
        ]
        event_realname_auth = (
            any(ticket_realname_values)
            if ticket_realname_values
            else normalized_bool(ticket_main.get("presetsPurchaser"))
        )

        return {
            "project_id": str(event_id),
            "name": name,
            "venue_name": str(ticket_main.get("address") or ticket_main.get("venueName") or "").strip(),
            "city_name": str(ticket_main.get("cityName") or "").strip(),
            "realname_auth": event_realname_auth,
            "tickets": [
                {
                    "ticket_id": str(ticket.get("ticketTypeId") or ticket.get("id") or ""),
                    "name": cls._ticket_name(ticket),
                    "square": str(first_present(ticket, "square", "sessionName", default="") or "").strip(),
                    "price": ticket.get("ticketPrice") or ticket.get("price") or 0,
                    "sale_start": first_present(ticket, "sellStartTime", "saleStartTime", default=""),
                    "sale_end": first_present(ticket, "sellEndTime", "saleEndTime", default=""),
                    "event_start": first_present(
                        ticket,
                        "ticketGPStartTime",
                        "eventStartTime",
                        "activityStartTime",
                        "showStartTime",
                        default="",
                    ),
                    "sale_status": first_present(ticket, "sellStatus", "saleStatus", default=""),
                    "purchase_limit": first_present(
                        ticket,
                        "purchaseNum",
                        "buyLimit",
                        "purchaseLimit",
                        "limitCount",
                        "maxBuyCount",
                        default=0,
                    ),
                    "remaining": first_present(
                        ticket,
                        "remainderNum",
                        "remainingNum",
                        "remainCount",
                        "stock",
                        default=None,
                    ),
                    "realname_auth": normalized_bool(first_present(
                        ticket,
                        "realnameAuth",
                        "realNameAuth",
                        default=event_realname_auth,
                    )),
                }
                for ticket in tickets
                if isinstance(ticket, dict) and cls._ticket_name(ticket)
            ],
            "source": "allcpp",
        }

    @staticmethod
    def _buyer_view(payload: dict | list) -> list[dict]:
        if isinstance(payload, dict):
            result = payload.get("result")
            if result is None:
                result = payload.get("data")
            if result is None:
                result = payload
        else:
            result = payload
        if isinstance(result, dict):
            rows = (
                result.get("list")
                or result.get("purchaserList")
                or result.get("buyerList")
                or []
            )
        else:
            rows = result
        if not isinstance(rows, list):
            return []
        buyers = []
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            name = str(
                row.get("realname")
                or row.get("realName")
                or row.get("name")
                or row.get("purchaserName")
                or row.get("buyerName")
                or ""
            ).strip()
            if not name:
                continue
            buyers.append({
                "id": str(row.get("purchaserId") or row.get("buyerId") or row.get("id") or index + 1),
                "name": name,
                "tel": str(row.get("mobile") or row.get("phone") or row.get("tel") or "").strip(),
                "personal_id": str(
                    row.get("idCard")
                    or row.get("idcard")
                    or row.get("personalId")
                    or row.get("identityNo")
                    or ""
                ).strip(),
            })
        return buyers

    @staticmethod
    def _profile_view(payload: dict) -> dict:
        """把 ALLCPP `/rest/my` 的本人资料收敛为用户端所需字段。"""
        if not isinstance(payload, dict):
            return {}
        result = payload.get("result")
        if result is None:
            result = payload.get("data")
        if result is None:
            result = payload
        if not isinstance(result, dict):
            return {}
        nested = result.get("user")
        profile = nested if isinstance(nested, dict) else result
        identity = profile.get("identity") if isinstance(profile.get("identity"), dict) else {}
        display_name = str(
            profile.get("nickname")
            or profile.get("nickName")
            or profile.get("displayName")
            or profile.get("userName")
            or profile.get("username")
            or profile.get("name")
            or profile.get("account")
            or identity.get("trueName")
            or ""
        ).strip()
        if not display_name:
            return {}
        return {
            "user_id": str(profile.get("id") or profile.get("userId") or ""),
            "display_name": display_name,
        }

    def account_profile(self, session: CppProcessSession) -> dict:
        """读取 ALLCPP 当前登录账号资料；失败时由调用方保留旧显示名。"""
        if not getattr(session, "platform_cookies", {}).get("JSESSIONID"):
            return {}
        try:
            response = httpx.get(
                f"{self.PLATFORM_USER_ORIGIN}/rest/my",
                cookies=session.platform_cookies,
                headers=self.PLATFORM_HEADERS,
                timeout=15,
                follow_redirects=False,
            )
            response.raise_for_status()
            return self._profile_view(response.json())
        except (httpx.HTTPError, ValueError):
            return {}

    def account_buyers(self, session: CppProcessSession) -> list[dict] | None:
        """读取 CPP 平台购票人；请求失败时保留数据库中的上次成功结果。"""
        if not getattr(session, "platform_cookies", {}).get("JSESSIONID"):
            return None
        try:
            response = httpx.get(
                f"{self.PLATFORM_ORIGIN}/allcpp/user/purchaser/getList.do",
                cookies=session.platform_cookies,
                headers=self.PLATFORM_HEADERS,
                timeout=15,
                follow_redirects=False,
            )
            response.raise_for_status()
            return self._buyer_view(response.json())
        except (httpx.HTTPError, ValueError):
            return None

    def refresh_account(self, account_id: str) -> list[dict] | None:
        """校验内存中的 ALLCPP 会话，并尽力刷新该账号的购票人。"""
        with self._lock:
            session = self._accounts.get(str(account_id))
        if not session or not session.platform_cookies.get("JSESSIONID"):
            raise CppRuntimeError("CPP 登录状态已失效，请重新登录")
        return self.account_buyers(session)

    def account_profile_by_id(self, account_id: str) -> dict:
        with self._lock:
            session = self._accounts.get(str(account_id))
        if not session or not session.platform_cookies.get("JSESSIONID"):
            raise CppRuntimeError("CPP 登录状态已失效，请重新登录")
        return self.account_profile(session)

    def account_snapshot(self, account_id: str) -> dict:
        """生成仅供隔离 Worker 派发的会话快照，不写入 CPP/B 站持久层。"""
        with self._lock:
            session = self._accounts.get(str(account_id))
        if not session or not session.platform_cookies.get("JSESSIONID"):
            raise CppRuntimeError("CPP 登录状态已失效，请重新登录后再创建抢票服务器")
        return {
            "account_id": str(account_id),
            "username": session.phone,
            "cookie": dict(session.platform_cookies),
        }

    def event_info(self, event_id: str, account_ids: set[str] | None = None) -> dict:
        """读取 ALLCPP 官方公开票档；有账号会话时沿用其 Cookie。"""
        with self._lock:
            sessions = [
                session for account_id, session in self._accounts.items()
                if (account_ids is None or account_id in account_ids)
                and session.platform_cookies.get("JSESSIONID")
            ]
        candidates = sessions or [None]
        last_error = "CPP 活动查询失败"
        for session in candidates:
            try:
                response = httpx.get(
                    f"{self.PLATFORM_ORIGIN}/allcpp/ticket/getTicketTypeList.do",
                    params={"eventMainId": str(event_id)},
                    cookies=session.platform_cookies if session else {},
                    headers=self.PLATFORM_HEADERS,
                    timeout=15,
                    follow_redirects=False,
                )
                response.raise_for_status()
                view = self._event_view(str(event_id), response.json())
                if view:
                    return view
                last_error = "没有读取到该 CPP 活动，请检查活动 ID"
            except (httpx.HTTPError, ValueError):
                last_error = "CPP 官方票档读取失败，请稍后重试"
        raise CppRuntimeError(last_error)

    def execute_task(self, account_id: str, task: dict) -> str:
        with self._lock:
            session = self._accounts.get(account_id)
        if not session or not session.platform_cookies.get("JSESSIONID"):
            raise CppRuntimeError("CPP 账号不在线，请用户重新登录后再启动")
        if session.process and session.process.poll() is None:
            raise CppRuntimeError("该 CPP 账号已有 cppticket 任务正在运行")
        self._start_process(session)
        menu = self._wait(session, ("输入选择", "=== 登录 ==="), timeout=20)
        if "=== 登录 ===" in menu:
            self.close(session)
            raise CppRuntimeError("CPP 平台登录已失效，请用户重新登录")
        cursor = len(session.output)
        self._send(session, "1")

        self._wait(session, ("请输入热门活动编号或自定义ID/URL",), timeout=20, after=cursor)
        event_id = str(task.get("event_id") or "").strip()
        if not event_id.isdigit():
            raise CppRuntimeError("CPP 申请缺少有效活动 ID")
        cursor = len(session.output)
        self._send(session, event_id)

        ticket_menu = self._wait(
            session,
            ("输入选项编号", "票务信息未公布", "输入格式有误"),
            timeout=30,
            after=cursor,
        )
        if "票务信息未公布" in ticket_menu or "输入格式有误" in ticket_menu:
            raise CppRuntimeError(ticket_menu.strip()[-300:])
        try:
            ticket_option = choose_ticket_option(ticket_menu, str(task.get("ticket_name") or ""))
        except ValueError as exc:
            raise CppRuntimeError(str(exc)) from exc
        cursor = len(session.output)
        self._send(session, ticket_option)

        buyer_menu = self._wait(
            session,
            ("请输入选项编号（多个用逗号分隔",),
            timeout=20,
            after=cursor,
        )
        try:
            buyer_options = choose_buyer_options(buyer_menu, list(task.get("buyers") or []))
        except ValueError as exc:
            raise CppRuntimeError(str(exc)) from exc
        cursor = len(session.output)
        self._send(session, buyer_options)

        self._wait(session, ("选择通知方式",), timeout=20, after=cursor)
        cursor = len(session.output)
        self._send(session, "1")

        result = self._wait(
            session,
            ("抢票成功", "创建订单成功", "请尽快支付", "任务已启动", "开始抢票", "等待开票") + self.FAILURE_MARKERS,
            timeout=45, after=cursor,
        )
        if any(marker in result for marker in self.FAILURE_MARKERS):
            raise CppRuntimeError(result.strip()[-240:])
        return result.strip()[-500:]

    def output(self, account_id: str) -> list[str]:
        with self._lock:
            session = self._accounts.get(account_id)
        if not session:
            return []
        return [line for line in self._clean(session.output).splitlines()[-200:] if line.strip()]

    def has_running_process(self, account_id: str) -> bool:
        with self._lock:
            session = self._accounts.get(account_id)
            return bool(session and session.process and session.process.poll() is None)

    def clear_idle_output(self, account_ids: list[str]) -> None:
        """清理已结束活动的进程输出，保留账号、Cookie 和其他活动的输出。"""
        with self._lock:
            for account_id in account_ids:
                session = self._accounts.get(account_id)
                if session and not self.has_running_process(account_id):
                    with session.lock:
                        session.output = ""

    def close_account(self, account_id: str) -> None:
        with self._lock:
            session = self._accounts.pop(account_id, None)
        if session:
            self.close(session)

    def stop_task_process(self, account_id: str) -> None:
        """停止当前抢票进程，但保留 ALLCPP 登录 Cookie 供更新后再次派发。"""
        with self._lock:
            session = self._accounts.get(account_id)
        if not session:
            return
        process = session.process
        if process and process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=3)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        session.process = None
        self._remove_workdir(session.workdir)

    def _remove_workdir(self, workdir: str) -> None:
        """只回收本 runtime 根目录下由 challenge_id 命名的临时目录。"""
        runtime_root = os.path.realpath(self.runtime_root)
        candidate = os.path.realpath(workdir)
        if (
            os.path.dirname(candidate) == runtime_root
            and re.fullmatch(r"[0-9a-f]{24}", os.path.basename(candidate))
        ):
            shutil.rmtree(candidate, ignore_errors=True)

    def close(self, session: CppProcessSession) -> None:
        process = session.process
        if process and process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=3)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        with self._lock:
            self._sessions.pop(session.challenge_id, None)
            if session.account_id and self._accounts.get(session.account_id) is session:
                self._accounts.pop(session.account_id, None)
        self._remove_workdir(session.workdir)
