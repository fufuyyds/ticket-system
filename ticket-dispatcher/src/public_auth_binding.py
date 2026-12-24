"""用户端短时授权的浏览器绑定；多页面签发时各自保存，不覆盖其他许可。"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping


def grant_binding_cookie_name(prefix: str, token: str) -> str:
    """仅用令牌摘要区分 Cookie，令牌本身仍由页面持有。"""
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()[:24]
    return f"{prefix}_{digest}"


def request_grant_binding(cookies: Mapping[str, str], prefix: str, token: str) -> str:
    """读取当前许可的绑定，兼容升级前尚未到期的共享 Cookie。"""
    return str(cookies.get(grant_binding_cookie_name(prefix, token)) or cookies.get(prefix) or "").strip()
