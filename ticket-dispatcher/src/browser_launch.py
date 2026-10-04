"""本机浏览器助手的一次性启动凭证。"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import secrets
import threading
import time


@dataclass(frozen=True)
class BrowserLaunchGrant:
    account_id: str
    account_owner_id: int
    actor_id: int
    expires_at: float


class BrowserLaunchGrantStore:
    """只在内存保存凭证摘要，兑换后立即销毁。"""

    def __init__(self, ttl_seconds: int = 60, max_entries: int = 4096):
        self.ttl_seconds = max(10, min(300, int(ttl_seconds)))
        self.max_entries = max(64, int(max_entries))
        self._grants: dict[str, BrowserLaunchGrant] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()

    def issue(
        self,
        *,
        account_id: str,
        account_owner_id: int,
        actor_id: int,
        now: float | None = None,
    ) -> tuple[str, BrowserLaunchGrant]:
        issued_at = time.monotonic() if now is None else float(now)
        token = secrets.token_urlsafe(32)
        grant = BrowserLaunchGrant(
            account_id=str(account_id),
            account_owner_id=int(account_owner_id),
            actor_id=int(actor_id),
            expires_at=issued_at + self.ttl_seconds,
        )
        with self._lock:
            self._purge_locked(issued_at)
            if len(self._grants) >= self.max_entries:
                oldest = min(self._grants, key=lambda key: self._grants[key].expires_at)
                self._grants.pop(oldest, None)
            self._grants[self._digest(token)] = grant
        return token, grant

    def consume(
        self,
        token: str,
        *,
        now: float | None = None,
    ) -> BrowserLaunchGrant | None:
        consumed_at = time.monotonic() if now is None else float(now)
        digest = self._digest(token)
        with self._lock:
            self._purge_locked(consumed_at)
            grant = self._grants.pop(digest, None)
        if not grant or grant.expires_at <= consumed_at:
            return None
        return grant

    def _purge_locked(self, now: float) -> None:
        expired = [
            digest
            for digest, grant in self._grants.items()
            if grant.expires_at <= now
        ]
        for digest in expired:
            self._grants.pop(digest, None)
