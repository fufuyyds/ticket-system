"""阿里云创建错误分类与重试时间计算；不持有任何业务状态。"""
from __future__ import annotations

import httpx

from .cloud import AliyunApiError


def provision_error_kind(exc: Exception) -> str:
    """返回 throttling/network/provider_5xx/permanent。"""
    if isinstance(exc, AliyunApiError):
        code = exc.code.lower()
        if "throttl" in code:
            return "throttling"
        if exc.status_code >= 500 or code in {
            "internalerror",
            "serviceunavailable",
            "serviceunavailabletemporarily",
            "systembusy",
        }:
            return "provider_5xx"
        return "permanent"
    if isinstance(exc, (httpx.RequestError, TimeoutError, ConnectionError)):
        return "network"
    text = str(exc).lower()
    if "throttl" in text:
        return "throttling"
    if any(marker in text for marker in ("timed out", "timeout", "connection reset")):
        return "network"
    return "permanent"


def next_minute_plus_three_seconds(now: float) -> float:
    return (int(float(now)) // 60 + 1) * 60 + 3
