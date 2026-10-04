"""Ticket Dispatcher 的 Bilibili 本机浏览器助手。"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


APP_NAME = "Ticket Bilibili Helper"
MAX_RESPONSE_BYTES = 256 * 1024


def _app_dir() -> Path:
    if sys.platform == "win32":
        root = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(root) / "TicketBiliHelper"
    return Path.home() / ".ticket-bilibili-helper"


APP_DIR = _app_dir()
PROFILE_DIR = APP_DIR / "profiles"
TRUST_FILE = APP_DIR / "trusted-servers.json"
LOG_FILE = APP_DIR / "helper.log"


def _setup_logging() -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=LOG_FILE,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        encoding="utf-8",
    )


def _message(kind: str, title: str, text: str) -> bool:
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        if kind == "ask":
            result = bool(messagebox.askyesno(title, text, parent=root))
        else:
            messagebox.showerror(title, text, parent=root)
            result = False
        root.destroy()
        return result
    except Exception:
        logging.exception("无法显示桌面提示")
        return False


def _fail(message: str) -> int:
    logging.error(message)
    _message("error", APP_NAME, message)
    return 1


def _normalized_api_base(value: str) -> str:
    parsed = urlsplit(str(value or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("管理后台地址无效")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("管理后台地址包含不允许的内容")
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{parsed.path.rstrip('/')}"


def _load_trusted_servers() -> set[str]:
    try:
        values = json.loads(TRUST_FILE.read_text(encoding="utf-8"))
        return {str(value) for value in values if isinstance(value, str)}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return set()


def _trust_server(api_base: str) -> bool:
    trusted = _load_trusted_servers()
    if api_base in trusted:
        return True
    warning = (
        f"管理后台 {api_base} 请求启动 Bilibili 账号浏览器。\n\n"
        "助手会从该地址读取一次性登录资料。仅在这是你自己的管理后台时选择“是”。"
    )
    if api_base.startswith("http://"):
        warning += "\n\n当前地址未使用 HTTPS，请只在可信网络中使用。"
    if not _message("ask", "信任管理后台", warning):
        return False
    trusted.add(api_base)
    TRUST_FILE.write_text(
        json.dumps(sorted(trusted), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return True


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _exchange(api_base: str, ticket: str) -> dict:
    endpoint = f"{api_base}/browser-helper/exchange"
    body = json.dumps({"ticket": ticket}).encode("utf-8")
    request = Request(
        endpoint,
        data=body,
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "TicketBiliHelper/1.0",
        },
    )
    try:
        response = build_opener(_NoRedirect()).open(request, timeout=15)
        raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("服务器响应过大")
        return json.loads(raw.decode("utf-8"))
    except HTTPError as exc:
        try:
            detail = json.loads(exc.read(MAX_RESPONSE_BYTES).decode("utf-8")).get("detail")
        except Exception:
            detail = ""
        raise RuntimeError(detail or f"服务器拒绝请求（{exc.code}）") from exc
    except URLError as exc:
        raise RuntimeError("无法连接管理后台，请检查网络") from exc


def _profile_path(account_id: str) -> Path:
    digest = hashlib.sha256(account_id.encode("utf-8")).hexdigest()[:20]
    return PROFILE_DIR / digest


def _open_browser(payload: dict) -> None:
    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("浏览器组件未安装，请重新运行安装程序") from exc

    account = payload.get("account") or {}
    account_id = str(account.get("id") or "").strip()
    cookies = payload.get("cookies") or []
    start_url = str(payload.get("start_url") or "https://www.bilibili.com/")
    if not account_id or not cookies:
        raise RuntimeError("服务器没有返回可用的账号 Cookie")
    if urlsplit(start_url).hostname not in {"bilibili.com", "www.bilibili.com"}:
        raise RuntimeError("服务器返回的 Bilibili 地址无效")

    profile = _profile_path(account_id)
    profile.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        try:
            context = playwright.chromium.launch_persistent_context(
                str(profile),
                headless=False,
                no_viewport=True,
                args=["--start-maximized", "--no-first-run", "--no-default-browser-check"],
            )
        except Exception as exc:
            raise RuntimeError(
                "该账号的浏览器可能已经打开，请先关闭后再试"
            ) from exc
        try:
            context.clear_cookies()
            context.add_cookies(cookies)
            page = context.pages[0] if context.pages else context.new_page()
            try:
                page.goto(start_url, wait_until="domcontentloaded", timeout=30_000)
            except PlaywrightTimeoutError:
                logging.warning("Bilibili 首页加载超时，保留浏览器供用户继续操作")
            while context.pages:
                try:
                    context.pages[0].wait_for_timeout(1_000)
                except Exception:
                    break
        finally:
            try:
                context.close()
            except Exception:
                pass


def main(argv: list[str]) -> int:
    _setup_logging()
    if len(argv) != 2:
        return _fail("启动参数不完整，请从账号管理页面点击浏览器图标")
    parsed = urlsplit(argv[1])
    if parsed.scheme != "ticket-bili" or parsed.hostname != "open":
        return _fail("无法识别的助手启动地址")
    values = parse_qs(parsed.query, keep_blank_values=False)
    ticket = str((values.get("ticket") or [""])[0]).strip()
    api_value = str((values.get("api") or [""])[0]).strip()
    if not ticket or len(ticket) > 256:
        return _fail("一次性凭证无效，请返回账号管理页面重试")
    try:
        api_base = _normalized_api_base(api_value)
    except ValueError as exc:
        return _fail(str(exc))
    if not _trust_server(api_base):
        return 0
    try:
        payload = _exchange(api_base, ticket)
        _open_browser(payload)
        return 0
    except Exception as exc:
        logging.exception("浏览器启动失败")
        return _fail(str(exc) or "浏览器启动失败")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
