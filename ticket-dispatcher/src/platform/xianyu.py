"""闲鱼扫码登录与成功订单收益查询。

二维码临时会话只保存在进程内存中；扫码确认后仅将闲鱼会话 Cookie 以
AES-GCM 密文写入本地 SQLite。对外接口从不返回 Cookie，也只允许查询当前
管理员审计范围内已经成功的闲鱼订单号。
"""
from __future__ import annotations

import asyncio
import base64
import binascii
from contextlib import asynccontextmanager, contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import hmac
import html
from http.cookiejar import Cookie
import json
import logging
import os
import random
import re
import secrets
import sqlite3
import threading
import time
import weakref
from typing import Any, Iterator
from urllib.parse import urlparse

from Crypto.Cipher import AES
from fastapi import APIRouter, HTTPException, Request, Response
import httpx

from ..api import (
    MAX_PUBLIC_TASKS,
    _can_access_owner,
    _can_manage_owner,
    _audit_snapshot_for_user,
    _owner_query_filter,
    _read_scope_key,
    _revenue_success_rows_for_user,
    _qr_data_url,
    _record_admin_operation,
    _request_admin,
    _visible_owner_ids_for,
    admin_public_tasks,
    register_api_router,
)
from ..config import load_accounts
from ..paths import XIANYU_DB_PATH, XIANYU_SECRET_PATH
from ..revenue_snapshot import RevenueSnapshotHistory
from .xianyu_renewal import renew_web_session as _renew_login_cookies


log = logging.getLogger("platform.xianyu")

_PASSPORT_HOST = "https://passport.goofish.com"
_MINI_LOGIN_URL = f"{_PASSPORT_HOST}/mini_login.htm"
_QR_GENERATE_URL = f"{_PASSPORT_HOST}/newlogin/qrcode/generate.do"
_QR_QUERY_URL = f"{_PASSPORT_HOST}/newlogin/qrcode/query.do"
_FACE_CHECK_URL = f"{_PASSPORT_HOST}/iv/photoVerify/check.do"
_MTOP_HOME_URL = (
    "https://h5api.m.goofish.com/h5/"
    "mtop.gaia.nodejs.gaia.idle.data.gw.v2.index.get/1.0/"
)
_MTOP_APP_KEY = "12574478"
_MTOP_BASE = "https://h5api.m.goofish.com/h5"
_MERCHANT_MTOP_APP_KEY = "34839810"
_MERCHANT_ORDER_API = "mtop.taobao.idle.trade.merchant.sold.get"
_MERCHANT_ORDER_PAGE_SIZE = 30
_MAX_MERCHANT_ORDER_PAGES = 20
_ALLOWED_COOKIE_DOMAINS = ("goofish.com", "taobao.com", "tmall.com")
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/138.0.0.0 Safari/537.36"
)
_QR_TTL_SECONDS = 300
_PRICE_CACHE_SECONDS = 300
_QUERY_RETRY_SECONDS = 60
_SESSION_CHECK_SECONDS = 300
_SESSION_RENEW_SECONDS = 3600
_SESSION_RENEW_RETRY_SECONDS = 300
_SESSION_MAINTENANCE_TICK_SECONDS = 60
_SESSION_BACKGROUND_CHECK_SECONDS = 180
_SESSION_BACKGROUND_RETRY_SECONDS = 300
_MAX_PRICE_ORDER_IDS = 100
_PRICE_QUERY_CONCURRENCY = 2
_SESSION_EXPIRY_CONFIRMATIONS = 2
_SESSION_EXPIRY_CONFIRM_INTERVAL_SECONDS = 60
_SESSION_EXPIRY_RESET_SECONDS = 10 * 60
_ORDER_ID_RE = re.compile(r"\d{12,24}")
_ITEM_ID_RE = re.compile(r"\d{6,24}")
_MERCHANT_ORDER_STATUSES = {
    "all": "所有状态",
    "pending_payment": "待付款",
    "processing": "处理中",
    "pending_ship": "待发货",
    "shipped": "已发货",
    "completed": "已完成",
    "refunding": "退款中",
    "refunded": "已退款",
    "cancelled": "已关闭",
}
_MAX_EVIDENCE_BYTES = 5 * 1024 * 1024
_MAX_ACTUAL_REVENUE_CENTS = 1_000_000_000
_EVIDENCE_MIME_TYPES = {
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/webp": (b"RIFF",),
}


class XianyuUpstreamError(RuntimeError):
    """闲鱼上游返回了无法用于业务展示的响应。"""


class XianyuMerchantSystemError(XianyuUpstreamError):
    """闲鱼卖家订单接口明确返回 COMMON_SYSTEM_ERROR。"""


class XianyuSessionExpired(XianyuUpstreamError):
    """闲鱼登录态已经失效。"""

class XianyuOrderMismatch(XianyuUpstreamError):
    """订单详情明确拒绝或返回了不匹配的订单。"""


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", str(value or "")):
        raise binascii.Error("invalid base64url")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _load_or_create_secret(path: str) -> bytes:
    configured = os.environ.get("XIANYU_SESSION_SECRET", "").strip()
    if configured:
        if len(configured) < 32:
            raise RuntimeError("XIANYU_SESSION_SECRET 至少需要 32 个字符")
        return configured.encode("utf-8")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if os.path.exists(path):
        flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        fd = os.open(path, flags)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "rb") as stream:
            secret = stream.read().strip()
        if len(secret) < 32:
            raise RuntimeError("xianyu.key 内容无效")
        return secret
    secret = secrets.token_urlsafe(48).encode("ascii")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(secret)
        stream.flush()
        os.fsync(stream.fileno())
    return secret


class XianyuRepository:
    """持久化加密登录态和不含个人信息的订单金额缓存。"""

    def delete_activity_orders(self, order_ids: list[str]) -> dict:
        """只清理已确认不被其他活动引用的本站缓存、人工上报和凭证。"""
        counts = {}
        with self._lock, self._connect() as db:
            for table in ("xianyu_order_prices", "xianyu_actual_revenue_reports", "xianyu_actual_revenue_removals"):
                counts[table] = 0
                for order_id in sorted(set(order_ids)):
                    counts[table] += db.execute(f"DELETE FROM {table} WHERE order_id=?", (order_id,)).rowcount
            for order_id in set(order_ids):
                db.execute("DELETE FROM xianyu_order_query_status WHERE order_id=?", (order_id,))
        return counts

    def __init__(
        self,
        db_path: str = XIANYU_DB_PATH,
        *,
        secret_path: str = XIANYU_SECRET_PATH,
        secret: bytes | None = None,
    ):
        self.db_path = db_path
        self.secret = secret or _load_or_create_secret(secret_path)
        self._lock = threading.RLock()
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path, timeout=10)
        try:
            connection.row_factory = sqlite3.Row
            with connection:
                yield connection
        finally:
            connection.close()

    def _init_db(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS xianyu_session (
                    id INTEGER PRIMARY KEY CHECK (id=1),
                    account_name TEXT NOT NULL,
                    account_id TEXT NOT NULL DEFAULT '',
                    cookies_ciphertext TEXT NOT NULL,
                    updated_at INTEGER NOT NULL,
                    verified_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS xianyu_admin_sessions (
                    owner_admin_id INTEGER PRIMARY KEY,
                    account_name TEXT NOT NULL,
                    account_id TEXT NOT NULL DEFAULT '',
                    cookies_ciphertext TEXT NOT NULL,
                    updated_at INTEGER NOT NULL,
                    verified_at INTEGER NOT NULL,
                    expiry_failure_count INTEGER NOT NULL DEFAULT 0,
                    expiry_failure_last_at INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS xianyu_broadcasts (
                    id TEXT PRIMARY KEY, owner INTEGER NOT NULL, fingerprint TEXT NOT NULL,
                    created INTEGER NOT NULL, updated INTEGER NOT NULL, state TEXT NOT NULL,
                    title TEXT NOT NULL, spec TEXT NOT NULL, total INTEGER NOT NULL,
                    sent INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_broadcast_owner ON xianyu_broadcasts(owner, created DESC);
                CREATE TABLE IF NOT EXISTS xianyu_shipping_receipts (
                    seller TEXT NOT NULL, order_id TEXT NOT NULL, owner INTEGER NOT NULL,
                    state TEXT NOT NULL, updated INTEGER NOT NULL, notice_state TEXT NOT NULL DEFAULT '',
                    notice_ciphertext TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (seller, order_id)
                );
                CREATE TABLE IF NOT EXISTS xianyu_refund_receipts (
                    seller TEXT NOT NULL, order_id TEXT NOT NULL, owner INTEGER NOT NULL,
                    state TEXT NOT NULL, updated INTEGER NOT NULL, notice_state TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (seller, order_id)
                );
                CREATE TABLE IF NOT EXISTS xianyu_review_receipts (
                    seller TEXT NOT NULL, order_id TEXT NOT NULL,
                    state TEXT NOT NULL, updated INTEGER NOT NULL,
                    PRIMARY KEY (seller, order_id)
                );
                CREATE TABLE IF NOT EXISTS xianyu_application_order_links (
                    order_id TEXT PRIMARY KEY, primary_order_id TEXT NOT NULL,
                    owner_admin_id INTEGER NOT NULL, business TEXT NOT NULL, task_id TEXT NOT NULL,
                    quantity INTEGER NOT NULL, primary_quantity INTEGER NOT NULL,
                    created_at INTEGER NOT NULL, created_by INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_xianyu_application_order_task
                    ON xianyu_application_order_links(business, task_id);
                CREATE TABLE IF NOT EXISTS xianyu_sent_texts (
                    job_id TEXT NOT NULL, recipient TEXT NOT NULL, sent_at INTEGER NOT NULL,
                    ciphertext TEXT NOT NULL, PRIMARY KEY(recipient, job_id)
                );
                CREATE TABLE IF NOT EXISTS xianyu_order_prices (
                    order_id TEXT PRIMARY KEY,
                    amount_cents INTEGER NOT NULL,
                    item_title TEXT NOT NULL DEFAULT '',
                    status_text TEXT NOT NULL DEFAULT '',
                    queried_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS xianyu_revenue_order_evidence (
                    owner_admin_id INTEGER NOT NULL,
                    order_id TEXT NOT NULL,
                    purchase_quantity INTEGER,
                    issue TEXT NOT NULL DEFAULT '',
                    item_title TEXT NOT NULL DEFAULT '',
                    checked_at INTEGER NOT NULL,
                    PRIMARY KEY(owner_admin_id, order_id)
                );
                CREATE TABLE IF NOT EXISTS xianyu_revenue_order_reviews (
                    business TEXT NOT NULL,
                    campaign_key TEXT NOT NULL,
                    owner_admin_id INTEGER NOT NULL,
                    row_key TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    reviewed_by INTEGER NOT NULL,
                    reviewed_at INTEGER NOT NULL,
                    PRIMARY KEY(business, campaign_key, owner_admin_id, row_key)
                );
                CREATE TABLE IF NOT EXISTS xianyu_order_query_status (
                    order_id TEXT PRIMARY KEY,
                    owner_admin_id INTEGER NOT NULL,
                    error TEXT NOT NULL,
                    checked_at INTEGER NOT NULL,
                    session_updated_at INTEGER NOT NULL DEFAULT 0,
                    session_revision TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS xianyu_actual_revenue_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id TEXT NOT NULL,
                    order_owner_admin_id INTEGER NOT NULL,
                    amount_cents INTEGER NOT NULL,
                    evidence_mime TEXT NOT NULL,
                    evidence_name TEXT NOT NULL DEFAULT '',
                    evidence_ciphertext TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    reporter_admin_id INTEGER NOT NULL,
                    reporter_name TEXT NOT NULL,
                    reported_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_xianyu_actual_revenue_order
                    ON xianyu_actual_revenue_reports(order_id, id DESC);
                CREATE TABLE IF NOT EXISTS xianyu_actual_revenue_removals (
                    order_id TEXT PRIMARY KEY,
                    order_owner_admin_id INTEGER NOT NULL,
                    last_removed_report_id INTEGER NOT NULL,
                    removed_reports INTEGER NOT NULL,
                    removed_by_admin_id INTEGER NOT NULL,
                    removed_by_name TEXT NOT NULL,
                    removed_at INTEGER NOT NULL
                );
                """
            )
            session_columns = {
                str(row["name"])
                for row in db.execute("PRAGMA table_info(xianyu_admin_sessions)")
            }
            if "expiry_failure_count" not in session_columns:
                db.execute(
                    "ALTER TABLE xianyu_admin_sessions ADD COLUMN "
                    "expiry_failure_count INTEGER NOT NULL DEFAULT 0"
                )
            if "expiry_failure_last_at" not in session_columns:
                db.execute(
                    "ALTER TABLE xianyu_admin_sessions ADD COLUMN "
                    "expiry_failure_last_at INTEGER NOT NULL DEFAULT 0"
                )
            for name, definition in (
                ("verification_state", "TEXT NOT NULL DEFAULT 'pending'"),
                ("verification_checked_at", "INTEGER NOT NULL DEFAULT 0"),
                ("verification_error", "TEXT NOT NULL DEFAULT ''"),
                ("session_revision", "TEXT NOT NULL DEFAULT ''"),
                ("renewal_attempted_at", "INTEGER NOT NULL DEFAULT 0"),
                ("renewal_succeeded_at", "INTEGER NOT NULL DEFAULT 0"),
                ("renewal_failure_count", "INTEGER NOT NULL DEFAULT 0"),
                ("renewal_next_at", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if name not in session_columns:
                    db.execute(f"ALTER TABLE xianyu_admin_sessions ADD COLUMN {name} {definition}")
            query_columns = {row["name"] for row in db.execute("PRAGMA table_info(xianyu_order_query_status)")}
            if "session_revision" not in query_columns:
                db.execute("ALTER TABLE xianyu_order_query_status ADD COLUMN session_revision TEXT NOT NULL DEFAULT ''")
            shipping_columns = {row["name"] for row in db.execute("PRAGMA table_info(xianyu_shipping_receipts)")}
            for name in ("notice_state", "notice_ciphertext"):
                if name not in shipping_columns:
                    db.execute(f"ALTER TABLE xianyu_shipping_receipts ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
            refund_columns = {row["name"] for row in db.execute("PRAGMA table_info(xianyu_refund_receipts)")}
            if "notice_state" not in refund_columns:
                db.execute("ALTER TABLE xianyu_refund_receipts ADD COLUMN notice_state TEXT NOT NULL DEFAULT ''")

    def _encryption_key(self) -> bytes:
        return hmac.new(
            self.secret,
            b"xianyu-session-encryption-v1",
            hashlib.sha256,
        ).digest()

    def _encrypt_cookies(self, cookies: list[dict]) -> str:
        plaintext = json.dumps(
            cookies,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        nonce = secrets.token_bytes(12)
        cipher = AES.new(self._encryption_key(), AES.MODE_GCM, nonce=nonce)
        cipher.update(b"xianyu-session|1")
        ciphertext, tag = cipher.encrypt_and_digest(plaintext)
        return ".".join(
            ("v1", _b64url(nonce), _b64url(ciphertext), _b64url(tag))
        )

    def _decrypt_cookies(self, encoded: str) -> list[dict]:
        try:
            version, nonce, ciphertext, tag = str(encoded).split(".")
            if version != "v1":
                raise ValueError("unsupported version")
            cipher = AES.new(
                self._encryption_key(),
                AES.MODE_GCM,
                nonce=_b64url_decode(nonce),
            )
            cipher.update(b"xianyu-session|1")
            plaintext = cipher.decrypt_and_verify(
                _b64url_decode(ciphertext),
                _b64url_decode(tag),
            )
            cookies = json.loads(plaintext.decode("utf-8"))
            if not isinstance(cookies, list):
                raise ValueError("invalid cookies")
            return [item for item in cookies if isinstance(item, dict)]
        except (
            ValueError,
            UnicodeDecodeError,
            json.JSONDecodeError,
            binascii.Error,
        ) as exc:
            raise XianyuSessionExpired("闲鱼登录态密文无法读取，请重新扫码登录") from exc

    def _encrypt_blob(self, content: bytes, purpose: bytes) -> str:
        nonce = secrets.token_bytes(12)
        cipher = AES.new(self._encryption_key(), AES.MODE_GCM, nonce=nonce)
        cipher.update(purpose)
        ciphertext, tag = cipher.encrypt_and_digest(content)
        return ".".join(
            ("v1", _b64url(nonce), _b64url(ciphertext), _b64url(tag))
        )

    def _decrypt_blob(self, encoded: str, purpose: bytes) -> bytes:
        try:
            version, nonce, ciphertext, tag = str(encoded).split(".")
            if version != "v1":
                raise ValueError("unsupported version")
            cipher = AES.new(
                self._encryption_key(),
                AES.MODE_GCM,
                nonce=_b64url_decode(nonce),
            )
            cipher.update(purpose)
            return cipher.decrypt_and_verify(
                _b64url_decode(ciphertext),
                _b64url_decode(tag),
            )
        except (ValueError, binascii.Error) as exc:
            raise XianyuUpstreamError("加密数据无法读取") from exc

    def _encrypt_evidence(self, content: bytes) -> str:
        return self._encrypt_blob(content, b"xianyu-revenue-evidence|1")

    def _decrypt_evidence(self, encoded: str) -> bytes:
        try:
            return self._decrypt_blob(encoded, b"xianyu-revenue-evidence|1")
        except XianyuUpstreamError as exc:
            raise XianyuUpstreamError("实际金额凭证无法读取") from exc

    def save_session(
        self,
        account_name: str,
        account_id: str,
        cookies: list[dict],
        owner_admin_id: int = 0,
        *,
        verified: bool = True,
        expected_cookies: list[dict] | None = None,
    ) -> dict:
        now = int(time.time())
        ciphertext = self._encrypt_cookies(cookies)
        with self._lock, self._connect() as db:
            if expected_cookies is not None and not self._same_session(db, owner_admin_id, expected_cookies):
                return self.status(owner_admin_id)
            revision = secrets.token_hex(12)
            if expected_cookies is not None:
                revision = str(db.execute("SELECT session_revision FROM xianyu_admin_sessions WHERE owner_admin_id=?", (int(owner_admin_id),)).fetchone()[0])
            db.execute(
                """
                INSERT INTO xianyu_admin_sessions
                    (owner_admin_id, account_name, account_id, cookies_ciphertext,
                     updated_at, verified_at, verification_state, verification_checked_at, session_revision)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner_admin_id) DO UPDATE SET
                    account_name=excluded.account_name,
                    account_id=excluded.account_id,
                    cookies_ciphertext=excluded.cookies_ciphertext,
                    updated_at=excluded.updated_at,
                    verified_at=excluded.verified_at,
                    verification_state=excluded.verification_state,
                    verification_checked_at=excluded.verification_checked_at,
                    verification_error='',
                    session_revision=excluded.session_revision,
                    expiry_failure_count=0,
                    expiry_failure_last_at=0
                """,
                (
                    int(owner_admin_id), str(account_name), str(account_id),
                    ciphertext, now, now if verified else 0,
                    "valid" if verified else "pending", now, revision,
                ),
            )
            if expected_cookies is None:
                # 新扫码获得独立的续期计划，日常查询验证不能推迟后台续期。
                db.execute(
                    "UPDATE xianyu_admin_sessions SET renewal_attempted_at=0, "
                    "renewal_succeeded_at=0, renewal_failure_count=0, renewal_next_at=? "
                    "WHERE owner_admin_id=?", (now + _SESSION_RENEW_SECONDS, int(owner_admin_id)),
                )
        return self.status(owner_admin_id)

    def claim_session_renewal(self, owner_admin_id: int, cookies: list[dict], *, recovery: bool = False) -> bool:
        """短租约合并多标签页和后台任务的续期请求；重启后仍遵守冷却时间。"""
        now = int(time.time())
        with self._lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not self._same_session(db, owner_admin_id, cookies):
                return False
            due = "(renewal_attempted_at=0 OR renewal_attempted_at<=?)" if recovery else "renewal_next_at<=?"
            threshold = now - _SESSION_RENEW_RETRY_SECONDS if recovery else now
            return bool(db.execute(
                f"UPDATE xianyu_admin_sessions SET renewal_attempted_at=?, renewal_next_at=? "
                f"WHERE owner_admin_id=? AND {due}",
                (now, now + _SESSION_RENEW_RETRY_SECONDS, int(owner_admin_id), threshold),
            ).rowcount)

    def finish_session_renewal(self, owner_admin_id: int, cookies: list[dict], *, success: bool) -> None:
        now = int(time.time())
        with self._lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not self._same_session(db, owner_admin_id, cookies):
                return
            count = int(db.execute(
                "SELECT renewal_failure_count FROM xianyu_admin_sessions WHERE owner_admin_id=?",
                (int(owner_admin_id),),
            ).fetchone()[0])
            failures = 0 if success else count + 1
            delay = _SESSION_RENEW_SECONDS if success else min(
                _SESSION_RENEW_SECONDS, _SESSION_RENEW_RETRY_SECONDS * 2 ** min(count, 4),
            )
            db.execute(
                "UPDATE xianyu_admin_sessions SET renewal_succeeded_at=CASE WHEN ? THEN ? "
                "ELSE renewal_succeeded_at END, renewal_failure_count=?, renewal_next_at=? WHERE owner_admin_id=?",
                (success, now, failures, now + delay, int(owner_admin_id)),
            )

    def sessions_due_for_renewal(self) -> list[int]:
        with self._lock, self._connect() as db:
            return [int(row[0]) for row in db.execute(
                "SELECT owner_admin_id FROM xianyu_admin_sessions WHERE renewal_next_at<=? ORDER BY owner_admin_id",
                (int(time.time()),),
            )]

    def sessions_due_for_verification(self) -> list[tuple[int, int]]:
        """提前验证已连接账号，临时失败则间隔重查；失效账号仍由续期计划恢复。"""
        now = int(time.time())
        with self._lock, self._connect() as db:
            rows = db.execute(
                "SELECT owner_admin_id,verification_checked_at FROM xianyu_admin_sessions "
                "WHERE (verification_state='valid' AND verification_checked_at<=?) "
                "OR (verification_state='pending' AND verification_checked_at<=?) "
                "ORDER BY verification_checked_at,owner_admin_id",
                (now - _SESSION_BACKGROUND_CHECK_SECONDS, now - _SESSION_BACKGROUND_RETRY_SECONDS),
            ).fetchall()
        return [(int(row[0]), int(row[1] or 0)) for row in rows]

    def rotate_session_cookies(self, owner_admin_id: int, cookies: list[dict], *, expected_cookies: list[dict]) -> bool:
        """保留续期中收到的凭据，但不会仅凭 Set-Cookie 标记账号有效。"""
        with self._lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not self._same_session(db, owner_admin_id, expected_cookies):
                return False
            db.execute(
                "UPDATE xianyu_admin_sessions SET cookies_ciphertext=? WHERE owner_admin_id=?",
                (self._encrypt_cookies(cookies), int(owner_admin_id)),
            )
            return True

    def _same_session(self, db, owner_admin_id: int, cookies: list[dict]) -> bool:
        row = db.execute("SELECT cookies_ciphertext FROM xianyu_admin_sessions WHERE owner_admin_id=?", (int(owner_admin_id),)).fetchone()
        if not row:
            return False
        try:
            return self._decrypt_cookies(row["cookies_ciphertext"]) == cookies
        except XianyuSessionExpired:
            return False

    def record_session_check(self, owner_admin_id: int, state: str, error: str = "", *, expected_cookies: list[dict] | None = None) -> bool:
        """保留凭据并记录真实校验结果；旧请求不得覆盖刚扫码的新会话。"""
        if state not in {"valid", "pending", "expired"}:
            raise ValueError("闲鱼登录校验状态不正确")
        with self._lock, self._connect() as db:
            if expected_cookies is not None and not self._same_session(db, owner_admin_id, expected_cookies):
                return False
            return bool(db.execute(
                "UPDATE xianyu_admin_sessions SET verification_state=?, verification_error=?, verification_checked_at=? WHERE owner_admin_id=?",
                (state, str(error), int(time.time()), int(owner_admin_id)),
            ).rowcount)

    @staticmethod
    def _session_status(row) -> dict:
        if not row:
            return {"connected": False, "has_session": False, "verification_state": "missing", "verification_checked_at": 0, "verification_error": "", "account_name": "", "account_id": "", "updated_at": 0, "verified_at": 0}
        state = str(row["verification_state"] or "pending")
        checked_at = int(row["verification_checked_at"] or 0)
        if state == "valid" and int(time.time()) - checked_at >= _SESSION_CHECK_SECONDS:
            state = "pending"
        return {
            "connected": state == "valid", "has_session": True,
            "verification_state": state, "verification_checked_at": checked_at,
            "verification_error": str(row["verification_error"] or ""),
            "account_name": str(row["account_name"] or "闲鱼账号"),
            "account_id": str(row["account_id"] or ""),
            "updated_at": int(row["updated_at"] or 0), "verified_at": int(row["verified_at"] or 0),
        }

    def status(self, owner_admin_id: int = 0) -> dict:
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT account_name, account_id, updated_at, verified_at, verification_state, verification_checked_at, verification_error "
                "FROM xianyu_admin_sessions WHERE owner_admin_id=?",
                (int(owner_admin_id),),
            ).fetchone()
        return self._session_status(row)

    def statuses(self, owner_admin_ids: set[int] | None = None) -> list[dict]:
        """返回可见管理员的登录状态摘要，不返回任何 Cookie。"""
        params: tuple[int, ...] = ()
        where = ""
        if owner_admin_ids is not None:
            normalized = tuple(sorted({int(value) for value in owner_admin_ids}))
            if not normalized:
                return []
            where = f" WHERE owner_admin_id IN ({','.join('?' for _ in normalized)})"
            params = normalized
        with self._lock, self._connect() as db:
            rows = db.execute(
                "SELECT owner_admin_id, account_name, account_id, updated_at, verified_at, verification_state, verification_checked_at, verification_error "
                f"FROM xianyu_admin_sessions{where} ORDER BY owner_admin_id",
                params,
            ).fetchall()
        return [
            {
                "owner_admin_id": int(row["owner_admin_id"]),
                **self._session_status(row),
            }
            for row in rows
        ]

    def load_cookies(self, owner_admin_id: int = 0) -> list[dict] | None:
        return self.load_session_cookies(owner_admin_id)[0]

    def load_session_cookies(self, owner_admin_id: int) -> tuple[list[dict] | None, str]:
        """同一次读取登录凭据和版本，重新扫码后不再复用旧账号缓存。"""
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT cookies_ciphertext, session_revision FROM xianyu_admin_sessions "
                "WHERE owner_admin_id=?",
                (int(owner_admin_id),),
            ).fetchone()
        if not row:
            return None, ""
        return self._decrypt_cookies(row["cookies_ciphertext"]), row["session_revision"]

    def clear_session(self, owner_admin_id: int = 0) -> None:
        with self._lock, self._connect() as db:
            db.execute(
                "DELETE FROM xianyu_admin_sessions WHERE owner_admin_id=?",
                (int(owner_admin_id),),
            )

    def confirm_session_expired(
        self,
        owner_admin_id: int = 0,
        *,
        now: int | None = None,
    ) -> dict:
        """合并同一波失效响应；确认失效后仍保留恢复凭据，直到用户主动移除。"""
        checked_at = int(time.time()) if now is None else int(now)
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT expiry_failure_count, expiry_failure_last_at "
                "FROM xianyu_admin_sessions WHERE owner_admin_id=?",
                (int(owner_admin_id),),
            ).fetchone()
            if not row:
                return {"count": 0, "counted": False, "cleared": True}

            count = int(row["expiry_failure_count"] or 0)
            last_at = int(row["expiry_failure_last_at"] or 0)
            elapsed = checked_at - last_at if last_at else None
            counted = (
                last_at == 0
                or elapsed is None
                or elapsed >= _SESSION_EXPIRY_CONFIRM_INTERVAL_SECONDS
            )
            if counted:
                if elapsed is None or elapsed > _SESSION_EXPIRY_RESET_SECONDS:
                    count = 1
                else:
                    count += 1
                last_at = checked_at

            if count >= _SESSION_EXPIRY_CONFIRMATIONS:
                db.execute(
                    "UPDATE xianyu_admin_sessions SET expiry_failure_count=?, "
                    "expiry_failure_last_at=?, verification_state='expired' WHERE owner_admin_id=?",
                    (min(count, _SESSION_EXPIRY_CONFIRMATIONS), last_at, int(owner_admin_id)),
                )
                return {"count": count, "counted": counted, "cleared": False}

            if counted:
                db.execute(
                    "UPDATE xianyu_admin_sessions SET "
                    "expiry_failure_count=?, expiry_failure_last_at=? "
                    "WHERE owner_admin_id=?",
                    (count, last_at, int(owner_admin_id)),
                )
            return {"count": count, "counted": counted, "cleared": False}

    def claim_legacy_session(self, owner_admin_id: int) -> None:
        """首次升级时把原全局登录态交给当前超级管理员。"""
        with self._lock, self._connect() as db:
            existing = db.execute(
                "SELECT 1 FROM xianyu_admin_sessions WHERE owner_admin_id=?",
                (int(owner_admin_id),),
            ).fetchone()
            if existing:
                return
            legacy = db.execute(
                "SELECT account_name, account_id, cookies_ciphertext, "
                "updated_at, verified_at FROM xianyu_session WHERE id=1"
            ).fetchone()
            if not legacy:
                return
            db.execute(
                """
                INSERT INTO xianyu_admin_sessions
                    (owner_admin_id, account_name, account_id, cookies_ciphertext,
                     updated_at, verified_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    int(owner_admin_id), legacy["account_name"],
                    legacy["account_id"], legacy["cookies_ciphertext"],
                    legacy["updated_at"], legacy["verified_at"],
                ),
            )
            db.execute("DELETE FROM xianyu_session WHERE id=1")

    def cached_prices(self, order_ids: list[str]) -> dict[str, dict]:
        if not order_ids:
            return {}
        placeholders = ",".join("?" for _ in order_ids)
        with self._lock, self._connect() as db:
            rows = db.execute(
                "SELECT order_id, amount_cents, item_title, status_text, queried_at "
                f"FROM xianyu_order_prices WHERE order_id IN ({placeholders})",
                tuple(order_ids),
            ).fetchall()
            checks = db.execute(
                "SELECT q.* FROM xianyu_order_query_status q "
                "LEFT JOIN xianyu_admin_sessions s ON s.owner_admin_id=q.owner_admin_id "
                f"WHERE q.order_id IN ({placeholders}) AND q.session_revision=COALESCE(s.session_revision,'')",
                tuple(order_ids),
            ).fetchall()
            quantity_checked = {str(row[0]) for row in db.execute(
                f"SELECT DISTINCT order_id FROM xianyu_revenue_order_evidence WHERE order_id IN ({placeholders})",
                tuple(order_ids),
            )}
        prices = {
            str(row["order_id"]): {
                "order_id": str(row["order_id"]),
                "amount_cents": int(row["amount_cents"]),
                "amount_yuan": f"{int(row['amount_cents']) / 100:.2f}",
                "item_title": str(row["item_title"] or ""),
                "status_text": str(row["status_text"] or ""),
                "queried_at": int(row["queried_at"] or 0),
                "cached": True,
                "quantity_checked": str(row["order_id"]) in quantity_checked,
            }
            for row in rows
        }
        for row in checks:
            order_id = str(row["order_id"])
            prices[order_id] = {
                **prices.get(order_id, {"order_id": order_id, "cached": False}),
                "error": str(row["error"]), "query_checked_at": int(row["checked_at"]),
                "stale": order_id in prices,
            }
        return prices

    def save_query_error(self, order_id: str, error: str, *, owner_admin_id: int, expected_cookies: list[dict] | None = None) -> bool:
        """查询失败与金额分开保存，刷新页面后仍能显示真实原因。"""
        with self._lock, self._connect() as db:
            if expected_cookies is not None:
                present = db.execute("SELECT 1 FROM xianyu_admin_sessions WHERE owner_admin_id=?", (int(owner_admin_id),)).fetchone()
                if present and not self._same_session(db, owner_admin_id, expected_cookies):
                    return False
            db.execute(
                "INSERT INTO xianyu_order_query_status (order_id,owner_admin_id,error,checked_at,session_updated_at,session_revision) "
                "VALUES (?,?,?,?,COALESCE((SELECT updated_at FROM xianyu_admin_sessions WHERE owner_admin_id=?),0),COALESCE((SELECT session_revision FROM xianyu_admin_sessions WHERE owner_admin_id=?),'')) "
                "ON CONFLICT(order_id) DO UPDATE SET owner_admin_id=excluded.owner_admin_id,error=excluded.error,checked_at=excluded.checked_at,session_updated_at=excluded.session_updated_at,session_revision=excluded.session_revision",
                (str(order_id), int(owner_admin_id), str(error), int(time.time()), int(owner_admin_id), int(owner_admin_id)),
            )
        return True

    def save_price(self, price: dict) -> dict:
        queried_at = int(price.get("queried_at") or time.time())
        with self._lock, self._connect() as db:
            db.execute(
                """
                INSERT INTO xianyu_order_prices
                    (order_id, amount_cents, item_title, status_text, queried_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(order_id) DO UPDATE SET
                    amount_cents=excluded.amount_cents,
                    item_title=excluded.item_title,
                    status_text=excluded.status_text,
                    queried_at=excluded.queried_at
                """,
                (
                    str(price["order_id"]),
                    int(price["amount_cents"]),
                    str(price.get("item_title") or ""),
                    str(price.get("status_text") or ""),
                    queried_at,
                ),
            )
            db.execute("DELETE FROM xianyu_order_query_status WHERE order_id=?", (str(price["order_id"]),))
            if price.get("verification_owner_id") and price.get("order_verified"):
                self._save_revenue_order_evidence(
                    db, price["verification_owner_id"], price["order_id"],
                    price.get("purchase_quantity"), "", queried_at, str(price.get("item_title") or ""),
                )
            elif price.get("verification_owner_id"):
                # 旧接口形态缺少身份或数量时标记核对尝试，避免立即重复请求。
                db.execute(
                    "INSERT OR IGNORE INTO xianyu_revenue_order_evidence "
                    "(owner_admin_id,order_id,purchase_quantity,issue,checked_at) VALUES (?,?,NULL,'',?)",
                    (int(price["verification_owner_id"]), str(price["order_id"]), queried_at),
                )
        return {
            **price,
            "amount_yuan": f"{int(price['amount_cents']) / 100:.2f}",
            "queried_at": queried_at,
            "cached": False,
            "quantity_checked": bool(price.get("verification_owner_id")),
        }

    @staticmethod
    def _save_revenue_order_evidence(db, owner_admin_id, order_id, quantity, issue, checked_at, item_title=""):
        db.execute(
            "INSERT INTO xianyu_revenue_order_evidence "
            "(owner_admin_id,order_id,purchase_quantity,issue,checked_at,item_title) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(owner_admin_id,order_id) DO UPDATE SET "
            "purchase_quantity=excluded.purchase_quantity,issue=excluded.issue,checked_at=excluded.checked_at,item_title=excluded.item_title "
            "WHERE excluded.checked_at>=xianyu_revenue_order_evidence.checked_at",
            (int(owner_admin_id), str(order_id), quantity, issue, int(checked_at), item_title),
        )

    def save_revenue_order_issue(self, owner_admin_id, order_id, issue):
        with self._lock, self._connect() as db:
            self._save_revenue_order_evidence(db, owner_admin_id, order_id, None, issue, time.time())

    @staticmethod
    def _public_actual_report(row: sqlite3.Row) -> dict:
        return {
            "id": int(row["id"]),
            "order_id": str(row["order_id"]),
            "order_owner_admin_id": int(row["order_owner_admin_id"]),
            "amount_cents": int(row["amount_cents"]),
            "amount_yuan": f"{int(row['amount_cents']) / 100:.2f}",
            "evidence_name": str(row["evidence_name"] or ("实际金额凭证" if row["evidence_ciphertext"] else "")),
            "evidence_mime": str(row["evidence_mime"]),
            "evidence_available": bool(row["evidence_ciphertext"]),
            "note": str(row["note"] or ""),
            "reporter_admin_id": int(row["reporter_admin_id"]),
            "reporter_name": str(row["reporter_name"]),
            "reported_at": int(row["reported_at"]),
        }

    def latest_actual_reports(self, order_ids: list[str]) -> dict[str, dict]:
        if not order_ids:
            return {}
        placeholders = ",".join("?" for _ in order_ids)
        with self._lock, self._connect() as db:
            rows = db.execute(
                "SELECT reports.* FROM xianyu_actual_revenue_reports reports "
                "JOIN (SELECT candidate.order_id, MAX(candidate.id) AS latest_id "
                "FROM xianyu_actual_revenue_reports candidate "
                "LEFT JOIN xianyu_actual_revenue_removals removals "
                "ON removals.order_id=candidate.order_id "
                f"WHERE candidate.order_id IN ({placeholders}) "
                "AND candidate.id > COALESCE(removals.last_removed_report_id, 0) "
                "GROUP BY candidate.order_id) latest "
                "ON latest.latest_id=reports.id",
                tuple(order_ids),
            ).fetchall()
        return {
            str(row["order_id"]): self._public_actual_report(row)
            for row in rows
        }

    def save_actual_report(
        self,
        *,
        order_id: str,
        order_owner_admin_id: int,
        amount_cents: int,
        evidence_mime: str,
        evidence_name: str,
        evidence_content: bytes,
        note: str,
        reporter_admin_id: int,
        reporter_name: str,
    ) -> dict:
        reported_at = int(time.time())
        ciphertext = self._encrypt_evidence(evidence_content) if evidence_content else ""
        with self._lock, self._connect() as db:
            cursor = db.execute(
                """
                INSERT INTO xianyu_actual_revenue_reports
                    (order_id, order_owner_admin_id, amount_cents,
                     evidence_mime, evidence_name, evidence_ciphertext,
                     note, reporter_admin_id, reporter_name, reported_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(order_id), int(order_owner_admin_id), int(amount_cents),
                    str(evidence_mime), str(evidence_name), ciphertext,
                    str(note), int(reporter_admin_id), str(reporter_name),
                    reported_at,
                ),
            )
            row = db.execute(
                "SELECT * FROM xianyu_actual_revenue_reports WHERE id=?",
                (int(cursor.lastrowid),),
            ).fetchone()
        return self._public_actual_report(row)

    def remove_actual_reports(
        self,
        *,
        order_id: str,
        order_owner_admin_id: int,
        removed_by_admin_id: int,
        removed_by_name: str,
    ) -> dict:
        """停用该订单当前全部人工上报，历史密文仍保留用于审计。"""
        removed_at = int(time.time())
        with self._lock, self._connect() as db:
            previous = db.execute(
                "SELECT last_removed_report_id FROM xianyu_actual_revenue_removals "
                "WHERE order_id=?",
                (str(order_id),),
            ).fetchone()
            previous_report_id = int(previous["last_removed_report_id"]) if previous else 0
            active = db.execute(
                "SELECT COUNT(*) AS total, MAX(id) AS latest_id "
                "FROM xianyu_actual_revenue_reports "
                "WHERE order_id=? AND order_owner_admin_id=? AND id>?",
                (str(order_id), int(order_owner_admin_id), previous_report_id),
            ).fetchone()
            removed_reports = int(active["total"] or 0)
            latest_id = int(active["latest_id"] or previous_report_id)
            if not removed_reports:
                return {
                    "order_id": str(order_id),
                    "removed_reports": 0,
                    "removed_at": removed_at,
                }
            db.execute(
                """
                INSERT INTO xianyu_actual_revenue_removals
                    (order_id, order_owner_admin_id, last_removed_report_id,
                     removed_reports, removed_by_admin_id, removed_by_name, removed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(order_id) DO UPDATE SET
                    order_owner_admin_id=excluded.order_owner_admin_id,
                    last_removed_report_id=excluded.last_removed_report_id,
                    removed_reports=excluded.removed_reports,
                    removed_by_admin_id=excluded.removed_by_admin_id,
                    removed_by_name=excluded.removed_by_name,
                    removed_at=excluded.removed_at
                """,
                (
                    str(order_id), int(order_owner_admin_id), latest_id,
                    removed_reports, int(removed_by_admin_id),
                    str(removed_by_name), removed_at,
                ),
            )
        return {
            "order_id": str(order_id),
            "removed_reports": removed_reports,
            "removed_at": removed_at,
        }

    def actual_report_evidence(self, report_id: int) -> dict | None:
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT * FROM xianyu_actual_revenue_reports WHERE id=?",
                (int(report_id),),
            ).fetchone()
        if not row or not row["evidence_ciphertext"]:
            return None
        return {
            **self._public_actual_report(row),
            "content": self._decrypt_evidence(row["evidence_ciphertext"]),
        }


@dataclass
class _PendingQr:
    client: httpx.AsyncClient
    login_data: dict[str, Any]
    created_at: float
    status: str = "new"
    face_htoken: str = ""
    face_qr_data_url: str = ""
    owner_admin_id: int = 0


_repository_instance: XianyuRepository | None = None
_repository_lock = threading.Lock()
_pending_qr: dict[str, _PendingQr] = {}
_pending_qr_lock = threading.RLock()
_session_operation_locks = weakref.WeakKeyDictionary()


def _session_operation_lock(repository, owner_admin_id: int) -> asyncio.Lock:
    """同一账号的续期、验证和订单查询串行使用 Cookie，避免覆盖更新。"""
    locks = _session_operation_locks.setdefault(asyncio.get_running_loop(), {})
    key = (getattr(repository, "db_path", id(repository)), int(owner_admin_id))
    return locks.setdefault(key, asyncio.Lock())


def _repository() -> XianyuRepository:
    global _repository_instance
    with _repository_lock:
        if _repository_instance is None:
            _repository_instance = XianyuRepository()
        return _repository_instance


def _repository_for(user: dict) -> XianyuRepository:
    repository = _repository()
    claim_legacy = getattr(repository, "claim_legacy_session", None)
    if user.get("role") == "super_admin" and callable(claim_legacy):
        claim_legacy(int(user["id"]))
    return repository


def _cookie_records(client: httpx.AsyncClient) -> list[dict]:
    records = []
    for cookie in client.cookies.jar:
        records.append({
            "name": str(cookie.name),
            "value": str(cookie.value),
            "domain": str(cookie.domain or ".goofish.com"),
            "path": str(cookie.path or "/"),
            "expires": int(cookie.expires) if cookie.expires else None,
            "secure": bool(cookie.secure),
            "domain_specified": bool(cookie.domain_specified),
            "path_specified": bool(cookie.path_specified),
            "http_only": cookie.has_nonstandard_attr("HttpOnly"),
        })
    return records


def _client_from_cookie_records(records: list[dict], *, transport=None) -> httpx.AsyncClient:
    cookies = httpx.Cookies()
    now = int(time.time())
    for item in records:
        expires = item.get("expires")
        if expires and int(expires) <= now:
            continue
        name = str(item.get("name") or "")
        value = str(item.get("value") or "")
        domain = str(item.get("domain") or ".goofish.com")
        path = str(item.get("path") or "/")
        if not name or not value or not any(
            domain.lstrip(".") == allowed
            or domain.lstrip(".").endswith(f".{allowed}")
            for allowed in _ALLOWED_COOKIE_DOMAINS
        ):
            continue
        cookies.jar.set_cookie(Cookie(
            version=0, name=name, value=value, port=None, port_specified=False,
            domain=domain, domain_specified=bool(item.get("domain_specified", True)),
            domain_initial_dot=domain.startswith("."), path=path,
            path_specified=bool(item.get("path_specified", True)),
            secure=bool(item.get("secure", False)), expires=int(expires) if expires else None,
            discard=not bool(expires), comment=None, comment_url=None,
            rest={"HttpOnly": None} if item.get("http_only") else {}, rfc2109=False,
        ))
    return httpx.AsyncClient(
        cookies=cookies,
        follow_redirects=True,
        timeout=15,
        headers={"User-Agent": _UA},
        trust_env=False,
        transport=transport,
    )


def _cookie_value(client: httpx.AsyncClient, name: str) -> str:
    # MTop 签名优先使用网站共享 Cookie，忽略已经到期的同名记录。
    for cookie in sorted(client.cookies.jar, key=lambda item: item.domain.lstrip(".") != "goofish.com"):
        if cookie.name == name and not cookie.is_expired() and (
            cookie.domain.lstrip(".") == "goofish.com" or cookie.domain.endswith(".goofish.com")
        ):
            return str(cookie.value or "")
    return ""


def _mtop_failure(payload: dict) -> str:
    values = payload.get("ret") or []
    if isinstance(values, str):
        values = [values]
    return " | ".join(str(value) for value in values)


async def _mtop_request(
    client: httpx.AsyncClient,
    api: str,
    data: dict | None = None,
    *,
    version: str = "1.0",
) -> dict:
    data_text = json.dumps(
        data or {},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    last_failure = ""
    for attempt in range(2):
        token_cookie = _cookie_value(client, "_m_h5_tk")
        token = token_cookie.split("_", 1)[0] if token_cookie else ""
        timestamp = str(int(time.time() * 1000))
        signature = hashlib.md5(
            f"{token}&{timestamp}&{_MTOP_APP_KEY}&{data_text}".encode("utf-8")
        ).hexdigest()
        response = await client.get(
            f"{_MTOP_BASE}/{api}/{version}/",
            params={
                "jsv": "2.7.3",
                "appKey": _MTOP_APP_KEY,
                "t": timestamp,
                "sign": signature,
                "v": version,
                "type": "originaljson",
                "dataType": "json",
                "accountSite": "xianyu",
                "data": data_text,
            },
            headers={
                "Origin": "https://www.goofish.com",
                "Referer": "https://www.goofish.com/",
            },
        )
        response.raise_for_status()
        try:
            payload = response.json()
        except ValueError as exc:
            raise XianyuUpstreamError("闲鱼接口返回了无法识别的数据") from exc
        failure = _mtop_failure(payload)
        if not failure or failure.startswith("SUCCESS"):
            return payload
        last_failure = failure
        upper = failure.upper()
        if "SESSION_EXPIRED" in upper or "SESSION过期" in failure:
            if attempt == 0 and _cookie_value(client, "_m_h5_tk") != token_cookie:
                continue
            raise XianyuSessionExpired("闲鱼登录状态已失效，请重新扫码登录")
        if attempt == 0 and (
            "TOKEN" in upper
            or _cookie_value(client, "_m_h5_tk") != token_cookie
        ):
            continue
        break
    log.info("闲鱼 MTop 请求未成功: api=%s ret=%s", api, last_failure[:160])
    if api == "mtop.idle.web.trade.order.detail":
        if any(marker in last_failure for marker in ("订单不存在", "交易不存在", "无权查看该订单", "无权查看此订单", "订单不属于当前用户")):
            raise XianyuOrderMismatch("闲鱼未找到该订单，或订单不属于本人账号")
        if any(marker in last_failure.upper() for marker in ("ORDER_NOT_EXIST", "TRADE_NOT_EXIST", "ORDER_NOT_FOUND")):
            raise XianyuOrderMismatch("闲鱼订单不存在")
    raise XianyuUpstreamError(
        "当前闲鱼账号暂时无法读取该订单，请确认订单属于已登录账号"
    )


async def _merchant_mtop_request(
    client: httpx.AsyncClient,
    data: dict,
) -> dict:
    """请求闲鱼卖家订单列表；与网页订单详情使用不同 appKey 和 POST 形态。"""
    data_text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    last_failure = ""
    for attempt in range(2):
        token_cookie = _cookie_value(client, "_m_h5_tk")
        token = token_cookie.split("_", 1)[0] if token_cookie else ""
        timestamp = str(int(time.time() * 1000))
        signature = hashlib.md5(
            f"{token}&{timestamp}&{_MERCHANT_MTOP_APP_KEY}&{data_text}".encode("utf-8")
        ).hexdigest()
        response = await client.post(
            f"{_MTOP_BASE}/{_MERCHANT_ORDER_API}/1.0/",
            params={
                "jsv": "2.7.2",
                "appKey": _MERCHANT_MTOP_APP_KEY,
                "t": timestamp,
                "sign": signature,
                "v": "1.0",
                "type": "json",
                "accountSite": "xianyu",
                "dataType": "json",
                "timeout": "20000",
                "api": _MERCHANT_ORDER_API,
                "valueType": "string",
                "sessionOption": "AutoLoginOnly",
            },
            data={"data": data_text},
            headers={
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
                "idle_site_biz_code": "COMMONPRO",
                "Origin": "https://seller.goofish.com",
                "Referer": "https://seller.goofish.com/",
            },
        )
        response.raise_for_status()
        try:
            payload = response.json()
        except ValueError as exc:
            raise XianyuUpstreamError("闲鱼卖家订单接口返回了无法识别的数据") from exc
        failure = _mtop_failure(payload)
        if not failure or failure.startswith("SUCCESS"):
            return payload
        last_failure = failure
        upper = failure.upper()
        if "SESSION_EXPIRED" in upper or "SESSION过期" in failure:
            if attempt == 0 and _cookie_value(client, "_m_h5_tk") != token_cookie:
                continue
            raise XianyuSessionExpired("闲鱼登录状态已失效，请重新扫码登录")
        if attempt == 0 and (
            "TOKEN" in upper
            or _cookie_value(client, "_m_h5_tk") != token_cookie
        ):
            continue
        break
    log.info("闲鱼卖家订单请求未成功: ret=%s", last_failure[:160])
    if last_failure.partition("::")[0] == "COMMON_SYSTEM_ERROR":
        raise XianyuMerchantSystemError("闲鱼卖家订单接口暂时异常，请稍后重试")
    raise XianyuUpstreamError("当前闲鱼账号暂时无法读取卖家订单，请稍后重试")


async def _verify_account(client: httpx.AsyncClient) -> dict:
    payload = await _mtop_request(client, "mtop.idle.web.user.page.nav")
    module = ((payload.get("data") or {}).get("module") or {})
    base = module.get("base") or {}
    account_name = str(
        base.get("displayName")
        or base.get("displayNick")
        or ""
    ).strip()
    if not account_name:
        raise XianyuSessionExpired("扫码已确认，但未读取到闲鱼账号，请重新扫码")
    return {
        "account_name": account_name,
        "account_id": str(base.get("activeSubAccount") or ""),
    }


def _order_detail_section(data: dict, key: str) -> dict:
    """兼容闲鱼订单详情的顶层结构与新版 components 结构。"""
    direct = data.get(key)
    if isinstance(direct, dict):
        return direct
    for component in data.get("components") or []:
        if not isinstance(component, dict):
            continue
        component_data = component.get("data") or {}
        if not isinstance(component_data, dict):
            continue
        nested = component_data.get(key)
        if isinstance(nested, dict):
            return nested
    return {}


def _price_value(data: dict) -> str:
    price_info = _order_detail_section(data, "priceInfo")
    amount = price_info.get("amount") or {}
    if isinstance(amount, dict):
        value = amount.get("value") or amount.get("text") or ""
    else:
        value = amount
    if value in (None, ""):
        value = price_info.get("payment") or price_info.get("totalPrice") or ""
    if value in (None, ""):
        value = _order_detail_section(data, "itemInfo").get("price") or ""
    return str(value or "").strip()


def _yuan_to_cents(value: str) -> int:
    normalized = re.sub(r"[^0-9.-]", "", str(value or "").replace(",", ""))
    try:
        amount = Decimal(normalized)
    except (InvalidOperation, ValueError) as exc:
        raise XianyuUpstreamError("闲鱼订单详情没有返回有效金额") from exc
    if amount < 0:
        raise XianyuUpstreamError("闲鱼订单详情返回了无效金额")
    return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _first_text(mapping: dict, *keys: str) -> str:
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, dict):
            value = value.get("text") or value.get("value")
        if value not in (None, ""):
            return str(value).strip()
    return ""


def _order_spec_parts(data: dict) -> tuple[str, str]:
    """读取订单商品规格，并将闲鱼的“规格名:规格值”拆成两个字段。"""
    item_info = _order_detail_section(data, "itemInfo")
    common = data.get("commonData") or {}
    raw = _first_text(item_info, "skuInfo", "skuText") or _first_text(
        common,
        "skuInfo",
        "skuText",
    )
    if not raw:
        return "", ""
    for separator in (":", "："):
        if separator in raw:
            name, value = raw.split(separator, 1)
            return name.strip(), value.strip()
    return "", raw.strip()


def _canonical_order_status(value: str) -> str:
    raw = str(value or "").strip()
    compact = re.sub(r"[\s，,。]", "", raw)
    exact = {
        "pending_payment": "待付款",
        "processing": "处理中",
        "pending_ship": "待发货",
        "shipped": "已发货",
        "completed": "交易完成",
        "refunding": "退款中",
        "refunded": "已退款",
        "cancelled": "已关闭",
    }
    if raw in exact:
        return exact[raw]
    if "处理中" in compact:
        return "处理中"
    if "退款关闭" in compact:
        return "已关闭"
    if any(token in compact for token in ("退款成功", "退款已完成", "已退款")):
        return "已退款"
    if "交易关闭" in compact and "退款" in compact:
        return "已退款"
    if any(token in compact for token in ("退款中", "退款处理", "等待退款")):
        return "退款中"
    if any(token in compact for token in ("交易成功", "交易完成", "已完成")):
        return "交易完成"
    if any(token in compact for token in ("已发货", "待买家确认收货", "等待买家收货")):
        return "已发货"
    if any(token in compact for token in ("待发货", "等待卖家发货", "买家已付款")):
        return "待发货"
    if any(token in compact for token in ("待付款", "等待买家付款", "未付款")):
        return "待付款"
    if any(token in compact for token in ("交易关闭", "订单关闭", "已取消")):
        return "已关闭"
    return ""


def _merchant_status_key(value: object, in_refund: object = False) -> str:
    if in_refund is True or str(in_refund or "").strip().lower() == "true":
        return "refunding"
    normalized = _canonical_order_status(str(value or ""))
    return {
        "待付款": "pending_payment",
        "处理中": "processing",
        "待发货": "pending_ship",
        "已发货": "shipped",
        "交易完成": "completed",
        "退款中": "refunding",
        "已退款": "refunded",
        "已关闭": "cancelled",
    }.get(normalized, "unknown")


def _parse_merchant_order(item: dict) -> dict | None:
    """只保留查漏所需字段，避免把买家昵称、电话和地址带入管理端。"""
    common = item.get("commonData") or {}
    order_id = str(common.get("orderId") or "").strip()
    if not order_id:
        return None
    status = _merchant_status_key(
        common.get("orderStatus"),
        common.get("inRefund"),
    )
    spec_name, spec_value = _order_spec_parts(item)
    return {
        "order_id": order_id,
        "item_id": str(common.get("itemId") or "").strip(),
        "status": status,
        "status_text": _MERCHANT_ORDER_STATUSES.get(status, "状态未知"),
        "created_at": str(common.get("createTime") or "").strip(),
        "spec_name": spec_name,
        "spec_value": spec_value,
    }


async def _fetch_merchant_orders(
    client: httpx.AsyncClient,
    status: str,
    *,
    max_pages: int = _MAX_MERCHANT_ORDER_PAGES,
    page_size: int = _MERCHANT_ORDER_PAGE_SIZE,
    parse_order=_parse_merchant_order,
    start_page: int = 1,
    order_id: str = "",
    request_page=None,
) -> dict:
    read_page = request_page or _merchant_mtop_request
    query_code = "NOT_SHIP" if status == "pending_ship" else "ALL"
    orders: dict[str, dict] = {}
    next_page = False
    total_count = 0
    for page in range(start_page, start_page + max(1, int(max_pages))):
        payload = await read_page(client, {
            "pageNumber": page,
            "rowsPerPage": page_size,
            "orderIds": order_id,
            "queryCode": query_code,
            "orderSearchParam": "{}",
        })
        module = ((payload.get("data") or {}).get("module") or {})
        try:
            total_count = max(total_count, int(module.get("totalCount") or 0))
        except (TypeError, ValueError):
            pass
        for item in module.get("items") or []:
            if not isinstance(item, dict):
                continue
            parsed = parse_order(item)
            if not parsed or (status != "all" and parsed["status"] != status):
                continue
            orders[parsed["order_id"]] = parsed
        next_page = str(module.get("nextPage") or "false").lower() == "true"
        if not next_page:
            break
    return {
        "orders": list(orders.values()),
        "total_count": total_count,
        "truncated": next_page,
    }


def _order_status_nodes(data: dict) -> list[dict]:
    direct = data.get("orderStatusNodeList")
    if isinstance(direct, list):
        return [node for node in direct if isinstance(node, dict)]
    for component in data.get("components") or []:
        if not isinstance(component, dict):
            continue
        component_data = component.get("data") or {}
        nodes = component_data.get("orderStatusNodeList")
        if isinstance(nodes, list):
            return [node for node in nodes if isinstance(node, dict)]
    return []


def _order_status_text(data: dict) -> str:
    """将闲鱼详情页状态标题和节点归一成订单明细使用的业务状态。"""
    status_info = _order_detail_section(data, "orderStatusInfo")
    common_info = data.get("commonInfo") or {}
    title = _first_text(
        status_info,
        "title",
        "statusText",
        "orderStatusText",
    ) or _first_text(
        common_info,
        "statusText",
        "orderStatusText",
        "orderStatus",
        "status",
    )
    normalized_title = _canonical_order_status(title)
    if normalized_title:
        return normalized_title

    nodes = _order_status_nodes(data)
    completed_titles = [
        str(node.get("title") or "").strip()
        for node in nodes
        if node.get("completed") is True and node.get("title")
    ]
    pending_titles = [
        str(node.get("title") or "").strip()
        for node in nodes
        if node.get("completed") is not True and node.get("title")
    ]
    for candidate in reversed(completed_titles):
        normalized = _canonical_order_status(candidate)
        if normalized in {"已退款", "退款中", "交易完成", "已发货", "已关闭"}:
            return normalized
    if any("待发货" in candidate for candidate in pending_titles):
        return "待发货"
    if any("已付款" in candidate for candidate in completed_titles):
        return "待发货"
    if any("待付款" in candidate for candidate in pending_titles):
        return "待付款"
    return title or (completed_titles[-1] if completed_titles else "状态未知")


async def _fetch_order_price(
    client: httpx.AsyncClient,
    order_id: str,
) -> dict:
    payload = await _mtop_request(
        client,
        "mtop.idle.web.trade.order.detail",
        {"tid": order_id},
    )
    data = payload.get("data") or {}
    returned_order_id = str(data.get("orderId") or "").strip()
    if returned_order_id and returned_order_id != order_id:
        raise XianyuOrderMismatch("闲鱼返回的订单号与申请填写的订单号不一致")
    if data.get("seller") is False:
        raise XianyuOrderMismatch("该闲鱼订单不属于当前卖家")
    amount_cents = _yuan_to_cents(_price_value(data))
    item_info = _order_detail_section(data, "itemInfo")
    raw_quantity = str(item_info.get("buyAmount") or "").strip()
    quantity = int(raw_quantity) if re.fullmatch(r"[1-9][0-9]{0,8}", raw_quantity) else None
    return {
        "order_id": order_id,
        "amount_cents": amount_cents,
        "item_title": _first_text(item_info, "title", "itemTitle", "name"),
        "status_text": _order_status_text(data),
        "queried_at": int(time.time()),
        "order_verified": returned_order_id == order_id and data.get("seller") is True,
        "purchase_quantity": quantity,
    }


async def _fetch_order_spec(
    client: httpx.AsyncClient,
    order_id: str,
) -> dict:
    payload = await _mtop_request(
        client,
        "mtop.idle.web.trade.order.detail",
        {"tid": order_id},
    )
    spec_name, spec_value = _order_spec_parts(payload.get("data") or {})
    return {
        "spec_name": spec_name,
        "spec_value": spec_value,
    }


def _public_order_error(exc: Exception) -> str:
    if isinstance(exc, XianyuSessionExpired):
        return "闲鱼登录状态已失效，请重新扫码登录"
    if isinstance(exc, XianyuUpstreamError):
        return str(exc)
    if isinstance(exc, httpx.HTTPError):
        return "闲鱼订单接口暂时不可用，请稍后重试"
    return "闲鱼订单金额暂时无法核对，请稍后重试"


def _confirm_expired_session(
    repository: XianyuRepository,
    owner_admin_id: int,
    exc: XianyuSessionExpired,
) -> bool:
    result = repository.confirm_session_expired(owner_admin_id)
    detail = str(exc).strip()[:120] or type(exc).__name__
    if result["cleared"]:
        log.warning(
            "管理员 %s 的闲鱼登录态经 %s 次间隔确认后已清除: %s",
            owner_admin_id,
            result["count"],
            detail,
        )
    elif result["counted"]:
        log.warning(
            "管理员 %s 的闲鱼登录校验异常（第 %s 次确认），已保留恢复凭据: %s",
            owner_admin_id,
            result["count"],
            detail,
        )
    else:
        log.info(
            "管理员 %s 的闲鱼登录校验在确认间隔内再次异常，仍保留登录态",
            owner_admin_id,
        )
    return bool(result["cleared"])


def _session_expiry_message(cleared: bool) -> str:
    if cleared:
        return "闲鱼登录状态经连续确认后已失效，请重新扫码登录"
    return "闲鱼登录校验已失效，请重新扫码登录（已保留登录状态凭据）"


def _handle_price_session_expiry(
    repository: XianyuRepository,
    owner_admin_id: int,
    exc: XianyuSessionExpired,
    *,
    confirm: bool,
    expected_cookies: list[dict] | None = None,
) -> bool:
    recorder = getattr(repository, "record_session_check", None)
    if callable(recorder):
        if not recorder(owner_admin_id, "expired", "闲鱼登录状态已失效，请重新扫码登录", expected_cookies=expected_cookies):
            return False
    if confirm:
        return _confirm_expired_session(repository, owner_admin_id, exc)
    detail = str(exc).strip()[:120] or type(exc).__name__
    log.warning(
        "管理员 %s 的闲鱼非强制价格校验异常，未累计失效确认并保留登录态: %s",
        owner_admin_id,
        detail,
    )
    return False


def _actual_amount_cents(value: Any) -> int:
    normalized = str(value if value is not None else "").strip().replace(",", "")
    try:
        amount = Decimal(normalized)
    except (InvalidOperation, ValueError) as exc:
        raise HTTPException(400, "请输入有效的实际金额") from exc
    if not amount.is_finite():
        raise HTTPException(400, "请输入有效的实际金额")
    try:
        cents = int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise HTTPException(400, "请输入有效的实际金额") from exc
    if amount < 0 or cents > _MAX_ACTUAL_REVENUE_CENTS:
        raise HTTPException(400, "实际金额超出允许范围")
    return cents


def _safe_report_id(value: Any) -> int:
    try:
        report_id = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return report_id if report_id > 0 else 0


def _decode_evidence_data_url(value: Any) -> tuple[str, bytes]:
    data_url = str(value or "")
    header, separator, encoded = data_url.partition(",")
    if not separator or not header.startswith("data:") or not header.endswith(";base64"):
        raise HTTPException(400, "请上传 JPG、PNG 或 WebP 图片凭证")
    mime_type = header[5:-7].lower()
    if mime_type not in _EVIDENCE_MIME_TYPES:
        raise HTTPException(400, "凭证仅支持 JPG、PNG 或 WebP 图片")
    try:
        content = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(400, "图片凭证内容无效") from exc
    if not content:
        raise HTTPException(400, "图片凭证不能为空")
    if len(content) > _MAX_EVIDENCE_BYTES:
        raise HTTPException(413, "图片凭证不能超过 5MB")
    if not any(content.startswith(prefix) for prefix in _EVIDENCE_MIME_TYPES[mime_type]):
        raise HTTPException(400, "图片凭证格式与文件内容不一致")
    if mime_type == "image/webp" and (len(content) < 12 or content[8:12] != b"WEBP"):
        raise HTTPException(400, "WebP 图片凭证内容无效")
    return mime_type, content


def _effective_prices(
    repository: XianyuRepository,
    prices: dict[str, dict],
    order_ids: list[str],
) -> dict[str, dict]:
    effective = dict(prices)
    report_loader = getattr(repository, "latest_actual_reports", None)
    reports = report_loader(order_ids) if callable(report_loader) else {}
    for order_id in order_ids:
        platform_price = effective.get(order_id)
        report = reports.get(order_id)
        if not report:
            if platform_price:
                effective[order_id] = {
                    **platform_price,
                    "amount_source": "xianyu",
                    "xianyu_amount_cents": platform_price.get("amount_cents"),
                }
            continue
        xianyu_amount_cents = (
            platform_price.get("amount_cents")
            if platform_price and platform_price.get("amount_cents") is not None
            else None
        )
        effective[order_id] = {
            **(platform_price or {"order_id": order_id, "cached": True}),
            "amount_cents": int(report["amount_cents"]),
            "amount_yuan": report["amount_yuan"],
            "amount_source": "manual",
            "xianyu_amount_cents": xianyu_amount_cents,
            "xianyu_stale": bool(platform_price and platform_price.get("stale")),
            "stale": False,
            "actual_report": report,
        }
    return effective


def _visible_success_xianyu_owners(
    user: dict,
    *,
    attempts: list[dict] | None = None,
    applications: list[dict] | None = None,
) -> dict[str, int]:
    owner_filter = _owner_query_filter(user)
    if attempts is None or applications is None:
        return _success_revenue_owners(_revenue_success_rows_for_user(user))
    attempts_by_job = {
        str(row.get("job_id")): row
        for row in attempts
        if row.get("job_id")
    }
    attempts_by_worker = {
        str(row.get("worker_id")): row
        for row in attempts
        if row.get("worker_id")
    }
    allowed: dict[str, int] = {}
    for application in applications:
        job_id = str(application.get("job_id") or "")
        worker_id = str(
            application.get("application_worker_id")
            or application.get("worker_id")
            or ""
        )
        attempt = attempts_by_job.get(job_id) or attempts_by_worker.get(worker_id) or {}
        owner_admin_id = int(
            application.get("owner_admin_id")
            or attempt.get("owner_admin_id")
            or owner_filter
            or 0
        )
        if not owner_admin_id or not _can_access_owner(user, owner_admin_id):
            continue
        if attempt.get("result_success") is not True:
            continue
        if not str(attempt.get("order_id") or "").strip():
            continue
        order_id = str(
            application.get("xianyu_order_id")
            or attempt.get("xianyu_order_id")
            or ""
        ).strip()
        # 占位订单也要先按归属授权，再由金额接口逐条返回格式错误。
        if order_id:
            allowed[order_id] = owner_admin_id
    return allowed


def _success_revenue_owners(rows: list[dict]) -> dict[str, int]:
    return {
        str(row["xianyu_order_id"]).strip(): int(row["owner_admin_id"])
        for row in rows
        if str(row.get("xianyu_order_id") or "").strip() and row.get("owner_admin_id")
    }


def _visible_cpp_success_xianyu_owners(user: dict) -> dict[str, int]:
    from ..cpp_business.router import repository as cpp_repository

    allowed: dict[str, int] = {}
    for task in cpp_repository.audit_tasks(_visible_owner_ids_for(user)):
        if task.get("status") != "success" and not task.get("success_at"):
            continue
        order_id = str(task.get("xianyu_order_id") or "").strip()
        owner_id = int(task.get("owner_admin_id") or 0)
        if order_id and owner_id and _can_access_owner(user, owner_id):
            allowed.setdefault(order_id, owner_id)
    return allowed


def _login_headers() -> dict[str, str]:
    return {
        "User-Agent": _UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Referer": f"{_PASSPORT_HOST}/",
        "Origin": _PASSPORT_HOST,
    }


def _trusted_login_url(value: str) -> str:
    """只允许跟随阿里登录域名的 HTTPS 地址，避免上游地址造成 SSRF。"""
    parsed = urlparse(str(value or ""))
    hostname = str(parsed.hostname or "").lower()
    if parsed.scheme != "https" or not any(
        hostname == allowed or hostname.endswith(f".{allowed}")
        for allowed in _ALLOWED_COOKIE_DOMAINS
    ):
        raise XianyuUpstreamError("闲鱼身份验证返回了无效地址，请重新扫码")
    return parsed.geturl()


def _response_payload(response: httpx.Response, failure: str) -> dict:
    try:
        payload = response.json()
    except ValueError as exc:
        raise XianyuUpstreamError(failure) from exc
    if not isinstance(payload, dict):
        raise XianyuUpstreamError(failure)
    return payload


async def _launch_api_qr() -> tuple[_PendingQr, str]:
    """按闲鱼网页协议生成二维码，全程不接收用户手工 Cookie。"""
    client = httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(30, read=60),
        headers=_login_headers(),
        trust_env=False,
    )
    try:
        # 先访问闲鱼 MTop 首页接口，让同一 Cookie jar 获取风控需要的基础 Cookie。
        await client.get(_MTOP_HOME_URL)
        response = await client.get(
            _MINI_LOGIN_URL,
            params={
                "lang": "zh_cn",
                "appName": "xianyu",
                "appEntrance": "web",
                "styleType": "vertical",
                "bizParams": "",
                "notLoadSsoView": "false",
                "notKeepLogin": "false",
                "isMobile": "false",
                "qrCodeFirst": "false",
                "stie": "77",
                "rnd": str(random.random()),
            },
        )
        match = re.search(r"window\.viewData\s*=\s*(\{.*?\});", response.text)
        if not match:
            raise XianyuUpstreamError("闲鱼登录参数获取失败，请稍后重试")
        try:
            view_data = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise XianyuUpstreamError("闲鱼登录参数无法识别，请稍后重试") from exc
        login_data = dict(view_data.get("loginFormData") or {})
        if not login_data:
            raise XianyuUpstreamError("闲鱼登录页未返回二维码参数，请稍后重试")
        login_data["umidTag"] = "SERVER"

        response = await client.get(_QR_GENERATE_URL, params=login_data)
        payload = _response_payload(response, "闲鱼二维码接口返回异常，请稍后重试")
        content = payload.get("content") or {}
        data = content.get("data") or {}
        if content.get("success") is not True or not data.get("codeContent"):
            raise XianyuUpstreamError("闲鱼二维码生成失败，请稍后重试")
        login_data.update({"t": data.get("t"), "ck": data.get("ck")})
        pending = _PendingQr(
            client=client,
            login_data=login_data,
            created_at=time.time(),
        )
        return pending, _qr_data_url(str(data["codeContent"]), box_size=10)
    except Exception:
        await client.aclose()
        raise


async def _prepare_face_verification(
    pending: _PendingQr,
    iframe_url: str,
) -> None:
    response = await pending.client.get(_trusted_login_url(iframe_url))
    normal_html = response.text
    htoken_match = re.search(r"htoken=([A-Za-z0-9_-]+)", normal_html)
    verify_modes_match = re.search(
        r'window\.location\.href\s*=\s*"(https://[^\"]*?/iv/mini/verify_modes\.htm\?[^\"]*)"',
        normal_html,
    )
    if not htoken_match or not verify_modes_match:
        raise XianyuUpstreamError("闲鱼身份验证页面无法识别，请重新扫码")
    verify_modes_url = html.unescape(verify_modes_match.group(1))
    if verify_modes_url.endswith("_umidfg="):
        verify_modes_url += "1"
    response = await pending.client.get(_trusted_login_url(verify_modes_url))
    face_match = re.search(
        r'new\s+Qrcode\(\{\s*text:\s*"([^\"]+)"',
        response.text,
    )
    if not face_match:
        raise XianyuUpstreamError("闲鱼身份验证二维码获取失败，请重新扫码")
    face_content = html.unescape(face_match.group(1).replace(r"\/", "/"))
    _trusted_login_url(face_content)
    pending.face_htoken = htoken_match.group(1)
    pending.face_qr_data_url = _qr_data_url(face_content, box_size=10)
    pending.status = "verification_required"
    pending.created_at = time.time()


async def _poll_face_verification(pending: _PendingQr) -> dict:
    response = await pending.client.get(
        _FACE_CHECK_URL,
        params={"htoken": pending.face_htoken},
        headers={
            **_login_headers(),
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": (
                f"{_PASSPORT_HOST}/iv/mini/identity_verify.htm"
                f"?htoken={pending.face_htoken}"
            ),
        },
    )
    payload = _response_payload(response, "闲鱼身份验证状态无法识别，请重试")
    content = payload.get("content") or {}
    code = str(content.get("code") or "")
    if code == "0":
        return {
            "status": "verification_required",
            "message": "请继续使用闲鱼 App 扫描身份验证二维码，并按手机提示完成验证",
            "qr_data_url": pending.face_qr_data_url,
        }
    if code != "3" or not content.get("url"):
        raise XianyuUpstreamError("闲鱼身份验证未完成，请重新生成二维码")
    await pending.client.get(_trusted_login_url(str(content["url"])))
    if not _cookie_value(pending.client, "unb"):
        raise XianyuUpstreamError("身份验证已完成，但登录凭证未返回，请重新扫码")
    pending.status = "confirmed"
    return {"status": "confirmed"}


async def _remove_pending(session_id: str) -> None:
    with _pending_qr_lock:
        pending = _pending_qr.pop(session_id, None)
    if pending:
        await pending.client.aclose()


async def _cleanup_pending() -> None:
    cutoff = time.time() - _QR_TTL_SECONDS
    with _pending_qr_lock:
        expired = [
            session_id
            for session_id, pending in _pending_qr.items()
            if pending.created_at < cutoff
        ]
    for session_id in expired:
        await _remove_pending(session_id)


def _session_renew_enabled() -> bool:
    return os.environ.get("XIANYU_SESSION_RENEW_ENABLED", "1").lower() not in {"0", "false", "off"}


async def _renew_session_client(repository, owner_admin_id: int, client, cookies: list[dict], *, recovery: bool = False) -> dict | None:
    """续期后必须实际读取到账号；旧任务不能覆盖新扫码或已移除的会话。"""
    if not _session_renew_enabled() or not any(item.get("name") == "unb" and item.get("value") for item in cookies):
        return None
    if not repository.claim_session_renewal(owner_admin_id, cookies, recovery=recovery):
        return None
    saved_cookies = cookies
    long_login_refreshed = False
    verified = False
    try:
        long_login_refreshed = await _renew_login_cookies(client)
        account = await _verify_account(client)
        updated = _cookie_records(client)
        if not repository.rotate_session_cookies(owner_admin_id, updated, expected_cookies=cookies):
            raise XianyuUpstreamError("闲鱼登录凭据已更新，请重试")
        saved_cookies = updated
        repository.save_session(account["account_name"], account["account_id"], updated, owner_admin_id, expected_cookies=updated)
        verified = True
        log.info("管理员 %s 的闲鱼后台会话维护完成，长登录续期=%s", owner_admin_id, long_login_refreshed)
        return account
    except (XianyuUpstreamError, httpx.HTTPError) as exc:
        updated = _cookie_records(client)
        if repository.rotate_session_cookies(owner_admin_id, updated, expected_cookies=cookies):
            saved_cookies = updated
            repository.record_session_check(
                owner_admin_id, "expired" if isinstance(exc, XianyuSessionExpired) else "pending",
                _public_order_error(exc), expected_cookies=updated,
            )
        long_login_refreshed = False
        # 不记录响应正文、Cookie 或带身份参数的上游 URL。
        log.info("管理员 %s 的闲鱼会话维护未通过，保留凭据并延后重试: %s", owner_admin_id, type(exc).__name__)
        raise
    finally:
        repository.finish_session_renewal(owner_admin_id, saved_cookies, success=long_login_refreshed and verified)


async def _verify_with_recovery(repository, owner_admin_id: int, client, cookies: list[dict]) -> tuple[dict, list[dict]]:
    try:
        return await _verify_account(client), cookies
    except XianyuSessionExpired:
        account = await _renew_session_client(repository, owner_admin_id, client, cookies, recovery=True)
        if account is None:
            raise
        return account, _cookie_records(client)


async def _maintain_sessions_once(repository) -> None:
    for owner_admin_id in repository.sessions_due_for_renewal():
        lock = _session_operation_lock(repository, owner_admin_id)
        if lock.locked():
            continue
        async with lock:
            try:
                cookies = repository.load_cookies(owner_admin_id)
                if not cookies:
                    continue
                client = _client_from_cookie_records(cookies)
                try:
                    await _renew_session_client(repository, owner_admin_id, client, cookies)
                finally:
                    await client.aclose()
            except (XianyuUpstreamError, httpx.HTTPError):
                # 状态与重试计划已记录；其他账号仍继续维护。
                continue
            except Exception as exc:  # noqa: BLE001 - 单账号异常不能终止后台服务
                log.warning("管理员 %s 的闲鱼会话维护发生异常: %s", owner_admin_id, type(exc).__name__)


async def _maintain_session_verifications_once(repository) -> None:
    semaphore = asyncio.Semaphore(_PRICE_QUERY_CONCURRENCY)

    async def check(owner_admin_id, checked_at):
        async with semaphore:
            lock = _session_operation_lock(repository, owner_admin_id)
            if lock.locked():
                return
            async with lock:
                status = repository.status(owner_admin_id)
                # 订单查询或前台验证可能已经更新了这份会话。
                if (not status.get("has_session") or status.get("verification_state") == "expired"
                        or int(status.get("verification_checked_at") or 0) != checked_at):
                    return
                try:
                    await _check_saved_session_locked(repository, owner_admin_id, force=True)
                except Exception as exc:  # noqa: BLE001
                    log.warning("管理员 %s 的闲鱼后台验证异常: %s", owner_admin_id, type(exc).__name__)

    await asyncio.gather(*(check(owner, checked_at)
                           for owner, checked_at in repository.sessions_due_for_verification()))


async def _session_maintenance_loop() -> None:
    log.info("闲鱼后台会话维护已启动：提前验证，每小时续期，失败后间隔重试")
    while True:
        try:
            repository = _repository()
            await asyncio.gather(
                _maintain_sessions_once(repository),
                _maintain_session_verifications_once(repository),
            )
        except Exception as exc:  # noqa: BLE001 - 下一轮仍继续维护
            log.warning("闲鱼后台续期检查异常: %s", type(exc).__name__)
        await asyncio.sleep(_SESSION_MAINTENANCE_TICK_SECONDS)


@asynccontextmanager
async def _xianyu_lifespan(_app):
    maintenance = asyncio.create_task(_session_maintenance_loop(), name="xianyu-session-maintenance") if _session_renew_enabled() else None
    try:
        yield
    finally:
        if maintenance is not None:
            maintenance.cancel()
            with suppress(asyncio.CancelledError):
                await maintenance
        with _pending_qr_lock:
            session_ids = list(_pending_qr)
        for session_id in session_ids:
            await _remove_pending(session_id)


router = APIRouter(
    prefix="/xianyu",
    tags=["xianyu"],
    lifespan=_xianyu_lifespan,
)


@router.get("/session")
def xianyu_session_status(request: Request):
    user = _request_admin(request)
    return _repository_for(user).status(int(user["id"]))


def xianyu_management_snapshot(request: Request) -> dict:
    """Return the complete read-only Xianyu state needed by management first paint."""
    user = _request_admin(request)
    repository = _repository_for(user)
    visible_ids = user.get("visible_owner_ids")
    owner_ids = None if user.get("role") == "super_admin" else {
        int(value) for value in (visible_ids or [user["id"]])
    }
    return {
        "session": repository.status(int(user["id"])),
        "sessions": repository.statuses(owner_ids),
    }


@router.get("/sessions")
def xianyu_sessions_status(request: Request):
    user = _request_admin(request)
    visible_ids = user.get("visible_owner_ids")
    owner_ids = None if user.get("role") == "super_admin" else {
        int(value) for value in (visible_ids or [user["id"]])
    }
    return _repository_for(user).statuses(owner_ids)


async def _check_saved_session(repository, owner_admin_id: int, *, force: bool = False) -> dict:
    async with _session_operation_lock(repository, owner_admin_id):
        return await _check_saved_session_locked(repository, owner_admin_id, force=force)


async def _check_saved_session_locked(repository, owner_admin_id: int, *, force: bool = False) -> dict:
    status = repository.status(owner_admin_id)
    if not status.get("has_session"):
        return status
    cooldown = _SESSION_CHECK_SECONDS if status.get("connected") else _QUERY_RETRY_SECONDS
    if not force and status.get("verification_checked_at") and int(time.time()) - int(status["verification_checked_at"]) < cooldown:
        return status
    try:
        cookies = repository.load_cookies(owner_admin_id)
    except XianyuSessionExpired:
        repository.record_session_check(owner_admin_id, "expired", "闲鱼登录凭据无法读取，请重新扫码登录")
        return repository.status(owner_admin_id)
    if not cookies:
        return repository.status(owner_admin_id)
    client = _client_from_cookie_records(cookies)
    try:
        account, cookies = await _verify_with_recovery(repository, owner_admin_id, client, cookies)
        repository.save_session(account["account_name"], account["account_id"], _cookie_records(client), owner_admin_id, expected_cookies=cookies)
    except XianyuSessionExpired:
        repository.record_session_check(owner_admin_id, "expired", "闲鱼登录状态已失效，请重新扫码登录", expected_cookies=cookies)
    except (XianyuUpstreamError, httpx.HTTPError) as exc:
        repository.record_session_check(owner_admin_id, "pending", _public_order_error(exc), expected_cookies=cookies)
    finally:
        await client.aclose()
    return repository.status(owner_admin_id)


@router.post("/sessions/verify")
async def xianyu_sessions_verify(body: dict, request: Request):
    user = _request_admin(request)
    repository = _repository_for(user)
    visible = None if user.get("role") == "super_admin" else set(_visible_owner_ids_for(user) or {int(user["id"])})
    sessions = repository.statuses(visible)
    requested = body.get("owner_ids")
    if requested is not None:
        if not isinstance(requested, list) or len(requested) > 100:
            raise HTTPException(400, "owner_ids 必须是最多 100 个代理 ID 的数组")
        try:
            owner_ids = {int(value) for value in requested}
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, "代理 ID 不正确") from exc
        if any(not _can_access_owner(user, owner_id) for owner_id in owner_ids):
            raise HTTPException(404, "闲鱼账号不存在")
        sessions = [item for item in sessions if item["owner_admin_id"] in owner_ids]
    semaphore = asyncio.Semaphore(_PRICE_QUERY_CONCURRENCY)
    async def check(item):
        async with semaphore:
            await _check_saved_session(repository, item["owner_admin_id"], force=body.get("force") is True)
    await asyncio.gather(*(check(item) for item in sessions))
    return {"session": repository.status(int(user["id"])), "sessions": repository.statuses(visible)}


def _invalid_order_price(order_id: str) -> dict:
    """格式错误只影响对应订单，不写入金额或触发登录态与上游查询。"""
    return {
        "order_id": order_id,
        "cached": False,
        "error": "闲鱼订单号格式不正确，请核对该记录填写的订单号",
        "error_code": "invalid_order_id",
        "query_checked_at": int(time.time()),
    }


def xianyu_cached_revenue_snapshot(
    request: Request,
    audit: dict | None = None,
) -> dict:
    """Return cached revenue only; live platform verification remains a background task."""
    user = _request_admin(request)
    owners = (
        _visible_success_xianyu_owners(
            user,
            attempts=audit.get("results"),
            applications=audit.get("applications"),
        )
        if audit is not None
        else _visible_success_xianyu_owners(user)
    )
    repository = _repository_for(user)
    return {
        "session": repository.status(int(user["id"])),
        "orders": _cached_revenue_prices(repository, owners),
    }


def _cached_revenue_prices(repository, owners):
    order_ids = list(owners)
    orders = []
    for start in range(0, len(order_ids), _MAX_PRICE_ORDER_IDS):
        batch = order_ids[start:start + _MAX_PRICE_ORDER_IDS]
        valid_ids = [order_id for order_id in batch if _ORDER_ID_RE.fullmatch(order_id)]
        cached = _effective_prices(repository, repository.cached_prices(valid_ids), valid_ids)
        cached.update({
            order_id: {**_invalid_order_price(order_id), "query_checked_at": 0}
            for order_id in batch if order_id not in valid_ids
        })
        orders.extend(
            {**(cached.get(order_id) or {"order_id": order_id, "cached": False}), "owner_admin_id": owners[order_id]}
            for order_id in batch
        )
    return orders


_revenue_history = RevenueSnapshotHistory()


def xianyu_revenue_history_snapshot(request: Request, cursor: str) -> dict:
    user = _request_admin(request)
    repository = _repository_for(user)
    rows = _revenue_success_rows_for_user(user)
    prices = _cached_revenue_prices(repository, _success_revenue_owners(rows))
    return {
        **_revenue_history.changes(_read_scope_key(user), cursor, rows=rows, prices=prices),
        "session": repository.status(int(user["id"])),
    }


@router.post("/qr/generate")
async def xianyu_qr_generate(request: Request):
    actor = _request_admin(request)
    # 所有代理均可管理自己的闲鱼登录态；目标账号始终取认证身份，接口不接受
    # owner_admin_id，因而不能代替其他代理扫码。
    owner_admin_id = int(actor["id"])
    await _cleanup_pending()
    with _pending_qr_lock:
        previous_ids = [
            session_id
            for session_id, pending in _pending_qr.items()
            if pending.owner_admin_id == owner_admin_id
        ]
    for previous_id in previous_ids:
        await _remove_pending(previous_id)
    try:
        pending, qr_data_url = await _launch_api_qr()
        pending.owner_admin_id = owner_admin_id
        session_id = secrets.token_urlsafe(24)
        with _pending_qr_lock:
            _pending_qr[session_id] = pending
        return {
            "session_id": session_id,
            "qr_data_url": qr_data_url,
            "expires_in": _QR_TTL_SECONDS,
            "status": "new",
        }
    except XianyuUpstreamError as exc:
        raise HTTPException(502, str(exc)) from exc
    except Exception as exc:
        log.warning("闲鱼扫码二维码生成失败: type=%s", type(exc).__name__)
        raise HTTPException(502, "闲鱼二维码生成暂时不可用，请稍后重试") from exc


@router.post("/qr/poll")
async def xianyu_qr_poll(body: dict, request: Request):
    actor = _request_admin(request)
    owner_admin_id = int(actor["id"])
    session_id = str(body.get("session_id") or "").strip()
    with _pending_qr_lock:
        pending = _pending_qr.get(session_id)
    if not pending or pending.owner_admin_id != owner_admin_id:
        raise HTTPException(404, "登录二维码已失效，请重新生成")
    if time.time() - pending.created_at > _QR_TTL_SECONDS:
        await _remove_pending(session_id)
        return {"status": "expired", "message": "二维码已失效，请重新生成"}
    try:
        if pending.status == "verification_required":
            face_result = await _poll_face_verification(pending)
            if face_result["status"] != "confirmed":
                return face_result
        elif pending.status != "confirmed":
            response = await pending.client.post(
                _QR_QUERY_URL,
                data=pending.login_data,
            )
            payload = _response_payload(
                response,
                "闲鱼扫码状态无法识别，请重新生成二维码",
            )
            data = ((payload.get("content") or {}).get("data") or {})
            qr_status = str(data.get("qrCodeStatus") or "")
            if qr_status == "NEW":
                return {"status": "new", "message": "等待闲鱼 App 扫码"}
            if qr_status == "SCANED":
                pending.status = "scanned"
                return {"status": "scanned", "message": "扫码成功，请在手机上确认登录"}
            if qr_status == "EXPIRED":
                await _remove_pending(session_id)
                return {"status": "expired", "message": "二维码已失效，请重新生成"}
            if qr_status != "CONFIRMED":
                await _remove_pending(session_id)
                return {"status": "cancelled", "message": "登录已取消，请重新生成"}
            if data.get("iframeRedirect") is True:
                iframe_url = str(data.get("iframeRedirectUrl") or "")
                await _prepare_face_verification(pending, iframe_url)
                return {
                    "status": "verification_required",
                    "message": "请继续使用闲鱼 App 扫描身份验证二维码，并按手机提示完成验证",
                    "qr_data_url": pending.face_qr_data_url,
                }
            pending.status = "confirmed"

        cookie_records = _cookie_records(pending.client)
        if not _cookie_value(pending.client, "unb"):
            raise XianyuUpstreamError("扫码已确认，但登录凭证未返回，请重新扫码")

        account = {
            "account_name": "已扫码闲鱼账号",
            "account_id": "",
        }
        account_verified = False
        try:
            account = await _verify_account(pending.client)
            account_verified = True
        except (XianyuUpstreamError, httpx.HTTPError, ValueError):
            log.info("闲鱼扫码已确认，平台有效性尚未验证，保存凭据等待校验")
        cookie_records = _cookie_records(pending.client)
        saved = _repository_for(actor).save_session(
            account["account_name"],
            account["account_id"],
            cookie_records,
            owner_admin_id,
            verified=account_verified,
        )
        log.info("管理员 %s 已更新自己的闲鱼扫码登录态", actor.get("id"))
        await _remove_pending(session_id)
        return {
            "status": "confirmed",
            "message": "闲鱼账号登录成功" if account_verified else "扫码已完成，等待平台验证登录状态",
            "session": saved,
        }
    except Exception as exc:
        log.warning("闲鱼扫码状态读取失败: type=%s", type(exc).__name__)
        await _remove_pending(session_id)
        detail = str(exc) if isinstance(exc, XianyuUpstreamError) else "闲鱼扫码状态读取失败，请重新生成二维码"
        raise HTTPException(502, detail) from exc


@router.delete("/session")
def xianyu_session_delete(request: Request):
    actor = _request_admin(request)
    _repository_for(actor).clear_session(int(actor["id"]))
    log.info("管理员 %s 已移除自己的闲鱼登录态", actor.get("id"))
    return {"status": "deleted"}


def _task_campaign_key(task: dict) -> str:
    assign_body = task.get("assign_body")
    assign_body = assign_body if isinstance(assign_body, dict) else {}
    return str(
        task.get("event_id")
        or task.get("project_id")
        or assign_body.get("project_id")
        or task.get("project_name")
        or assign_body.get("project_name")
        or task.get("label")
        or "未归属活动"
    ).strip()


def _sale_window_ms(value: object) -> int:
    if value in (None, ""):
        return 0
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        numeric = 0
    if numeric > 0:
        return round(numeric if numeric > 100_000_000_000 else numeric * 1000)
    raw = str(value).strip()
    if not raw:
        return 0
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone(timedelta(hours=8)))
        return round(parsed.timestamp() * 1000)
    except ValueError:
        return 0


def _task_sale_window_ms(task: dict) -> int:
    assign_body = task.get("assign_body")
    assign_body = assign_body if isinstance(assign_body, dict) else {}
    return _sale_window_ms(task.get("deadline") or assign_body.get("deadline") or task.get("sale_time"))


def _selected_campaign_scopes(
    body: dict,
    default_business: str,
) -> set[tuple[str, str, int]]:
    """解析上号详情的活动/开抢时间多选范围，兼容旧版单选请求。"""
    raw_scopes = body.get("campaign_scopes")
    if raw_scopes is None:
        campaign_key = str(body.get("campaign_key") or "all").strip() or "all"
        sale_window_ms = _sale_window_ms(body.get("sale_window_ms"))
        return set() if campaign_key == "all" and not sale_window_ms else {
            (default_business, campaign_key, sale_window_ms)
        }
    if not isinstance(raw_scopes, list) or len(raw_scopes) > 100:
        raise HTTPException(400, "活动筛选不正确")
    scopes: set[tuple[str, str, int]] = set()
    for raw_scope in raw_scopes:
        if not isinstance(raw_scope, dict):
            raise HTTPException(400, "活动筛选不正确")
        campaign_key = str(raw_scope.get("campaign_key") or "").strip()
        business = str(raw_scope.get("business") or default_business).strip().lower()
        if business not in {"bilibili", "cpp"}:
            raise HTTPException(400, "活动筛选不正确")
        if not campaign_key or campaign_key == "all":
            raise HTTPException(400, "活动筛选不正确")
        scopes.add((business, campaign_key, _sale_window_ms(raw_scope.get("sale_window_ms"))))
    return scopes


def _task_matches_campaign_scopes(task: dict, scopes: set[tuple[str, str, int]]) -> bool:
    if not scopes:
        return True
    task_business = str(task.get("_reconciliation_business") or "bilibili").strip().lower()
    task_campaign_key = _task_campaign_key(task)
    task_sale_window_ms = _task_sale_window_ms(task)
    return any(
        task_business == business
        and task_campaign_key == campaign_key
        and (not sale_window_ms or task_sale_window_ms == sale_window_ms)
        for business, campaign_key, sale_window_ms in scopes
    )


def _task_xianyu_order_id(task: dict) -> str:
    assign_body = task.get("assign_body")
    assign_body = assign_body if isinstance(assign_body, dict) else {}
    return str(
        task.get("xianyu_order_id")
        or assign_body.get("xianyu_order_id")
        or ""
    ).strip()


def _application_ticket_count(task: dict) -> int:
    raw = task.get("count") or task.get("quantity") or task.get("ticket_count")
    try:
        return int(raw or (task.get("assign_body") or {}).get("count") or len(task.get("buyer_ids") or []))
    except (ValueError, TypeError):
        return 0


def _task_account_name(task: dict, accounts: dict[str, Any]) -> str:
    """优先使用账号仓库中的当前 B 站用户名，绝不把内部账号 ID 当名称。"""
    account_id = str(task.get("account_id") or "").strip()
    current = accounts.get(account_id)
    if isinstance(current, dict):
        current_name = str(current.get("username") or current.get("display_name") or "").strip()
    else:
        current_name = str(getattr(current, "username", "") or "").strip()
    for candidate in (
        current_name,
        str(task.get("username") or "").strip(),
        str(task.get("account_label") or "").strip(),
    ):
        if candidate and candidate != account_id:
            return candidate
    return "账号已删除" if account_id else "—"


def _cpp_application_tasks(user: dict) -> tuple[list[dict], dict[str, Any]]:
    """读取 CPP 独立任务，只供共享闲鱼订单核对使用。"""
    from ..cpp_business.router import repository as cpp_repository

    owner_ids = _visible_owner_ids_for(user)
    accounts = {
        str(item.get("account_id") or ""): item
        for item in cpp_repository.accounts(owner_ids)
    }
    return cpp_repository.tasks(owner_ids, limit=MAX_PUBLIC_TASKS), accounts


def _business_application_tasks(business: str, request: Request, user: dict) -> tuple[list[dict], dict[str, Any]]:
    """按业务边界读取闲鱼上号详情所需申请，绝不互相读取任务数据。"""
    if business == "cpp":
        cpp_tasks, cpp_accounts = _cpp_application_tasks(user)
        return [{**task, "_reconciliation_business": "cpp"} for task in cpp_tasks], cpp_accounts
    bilibili_tasks = [
        {**task, "_reconciliation_business": "bilibili"}
        for task in (admin_public_tasks(request=request, limit=MAX_PUBLIC_TASKS).get("tasks") or [])
    ]
    return bilibili_tasks, dict(load_accounts())


def _reconciliation_application_tasks(request: Request, user: dict) -> tuple[list[dict], dict[str, Any]]:
    """上号详情仅联合读取两端快照，供只读订单核对，不改变任何业务任务。"""
    bilibili_tasks, bilibili_accounts = _business_application_tasks("bilibili", request, user)
    cpp_tasks, cpp_accounts = _business_application_tasks("cpp", request, user)
    return [*bilibili_tasks, *cpp_tasks], {**bilibili_accounts, **cpp_accounts}


def _reconciliation_owner_scope(user, raw_owner_id):
    """只读取管理员有权核对且已连接闲鱼账号的代理。"""
    selected_owner_id: int | None = None
    if raw_owner_id not in (None, "", "all"):
        try:
            selected_owner_id = int(raw_owner_id)
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, "代理筛选不正确") from exc
        if not _can_access_owner(user, selected_owner_id):
            raise HTTPException(404, "代理不存在")

    repository = _repository_for(user)
    visible_owner_ids = _visible_owner_ids_for(user)
    session_rows = repository.statuses(visible_owner_ids)
    sessions = {
        int(item.get("owner_admin_id") or 0): item
        for item in session_rows
        if item.get("connected") is not False
        and (visible_owner_ids is None or int(item.get("owner_admin_id") or 0) in visible_owner_ids)
    }
    if selected_owner_id is not None:
        if selected_owner_id not in sessions:
            raise HTTPException(409, "所选代理尚未扫码登录闲鱼账号")
        owner_ids = [selected_owner_id]
    else:
        owner_ids = sorted(sessions)
        if not owner_ids:
            raise HTTPException(409, "当前代理范围内没有已登录的闲鱼账号")

    return repository, owner_ids, sessions


@router.get("/orders/products")
async def xianyu_reconciliation_products(request: Request, owner_admin_id: str = "all", force: bool = False):
    """上号详情商品目录，仅返回商品 ID 与标题。"""
    from .xianyu_broadcast import _seller_session
    from .xianyu_order_preview import preview_orders

    user = _request_admin(request)
    repository, owner_ids, _ = _reconciliation_owner_scope(user, owner_admin_id)
    products = {}
    errors = []
    for owner in owner_ids:
        try:
            async with _seller_session(repository, owner) as (client, _, cache):
                orders, partial = await preview_orders(client, cache, force=force, allow_partial=True)
                if partial:
                    errors.append({"owner_admin_id": owner, "message": "订单目录不完整，请刷新重试"})
                for order in orders:
                    item_id = str(order.get("item_id") or "")
                    if not _ITEM_ID_RE.fullmatch(item_id):
                        continue
                    title = str(order.get("title") or item_id)
                    if item_id not in products or products[item_id]["title"] == item_id:
                        products[item_id] = {"item_id": item_id, "title": title}
        except HTTPException as exc:
            errors.append({"owner_admin_id": owner, "message": str(exc.detail)})
    return {"items": list(products.values()), "errors": errors}


@router.post("/orders/missing-applications")
async def xianyu_missing_application_orders(body: dict, request: Request):
    """列出闲鱼中存在、但当前控制台活动批次里没有申请的卖家订单。"""
    from .xianyu_application_links import group_links, read_links, suggest_links
    from .xianyu_order_preview import _parse_shipping_order

    user = _request_admin(request)
    business = str(body.get("business") or "bilibili").strip().lower()
    if business not in {"bilibili", "cpp"}:
        raise HTTPException(400, "业务类型不正确")
    item_id = str(body.get("item_id") or "").strip()
    if not _ITEM_ID_RE.fullmatch(item_id):
        raise HTTPException(400, "请输入正确的闲鱼商品 ID")
    status = str(body.get("status") or "pending_ship").strip()
    if status not in _MERCHANT_ORDER_STATUSES:
        raise HTTPException(400, "闲鱼订单状态不正确")

    raw_specs = body.get("specs") or []
    if not isinstance(raw_specs, list) or len(raw_specs) > 50:
        raise HTTPException(400, "规格筛选不正确")
    selected_specs: set[tuple[str, str]] = set()
    for raw_spec in raw_specs:
        if not isinstance(raw_spec, dict):
            raise HTTPException(400, "规格筛选不正确")
        spec = (
            str(raw_spec.get("name") or "").strip(),
            str(raw_spec.get("value") or "").strip(),
        )
        if not any(spec) and raw_spec.get("unspecified") is not True:
            raise HTTPException(400, "规格筛选不正确")
        selected_specs.add(spec)

    campaign_scopes = _selected_campaign_scopes(body, business)
    repository, owner_ids, sessions = _reconciliation_owner_scope(user, body.get("owner_admin_id"))

    tasks, accounts = _reconciliation_application_tasks(request, user)
    supplemental = group_links(await asyncio.to_thread(read_links, repository))
    existing_orders: set[tuple[int, str]] = set()
    observed_links = set()
    scoped_applications: list[dict] = []
    link_candidates: list[dict] = []
    for task in tasks:
        owner_admin_id = int(task.get("owner_admin_id") or 0)
        if owner_admin_id not in owner_ids:
            continue
        # 仅以所选来源、活动与开抢时间的并集核对，避免未选的另一端活动影响结果。
        order_id = _task_xianyu_order_id(task)
        is_current_campaign = _task_matches_campaign_scopes(task, campaign_scopes)
        if not order_id or not is_current_campaign:
            continue
        task_id = str(task.get("task_id") or task.get("id") or task.get("application_task_id") or "")
        source = str(task.get("_reconciliation_business") or business)
        link_key = (source, task_id, owner_admin_id, order_id)
        related = supplemental.get(link_key, [])
        if related:
            observed_links.add(link_key)
        existing_orders.add((owner_admin_id, order_id))
        existing_orders.update((owner_admin_id, link["order_id"]) for link in related)
        application = {
            "task_id": task_id, "order_id": order_id, "owner_admin_id": owner_admin_id,
            "account_label": _task_account_name(task, accounts), "business": source,
            "created_at": task.get("created_at") or task.get("application_created_at") or 0,
            "status": str(task.get("status") or task.get("application_status") or "").strip(),
        }
        scoped_applications.append(application)
        quantity = _application_ticket_count(task)
        if task_id and quantity > 1 and _can_manage_owner(user, owner_admin_id) and re.fullmatch(r"[0-9]{12,24}", order_id):
            link_candidates.append({
                **application, "quantity": quantity, "sale_at": _task_sale_window_ms(task),
                "event_name": task.get("project_name") or task.get("event_name") or task.get("label") or "",
                "linked_quantity": sum(link["quantity"] for link in related),
            })

    # 结束的申请可能已退出调度列表，已保存的关联仍按原活动批次核对。
    for source in ("bilibili", "cpp"):
        archived_keys = {key for key in supplemental.keys() - observed_links
                         if key[0] == source and key[2] in owner_ids}
        if not archived_keys:
            continue
        if source == "bilibili":
            archive = (await asyncio.to_thread(_audit_snapshot_for_user, user))["applications"]
        else:
            from ..cpp_business.router import repository as cpp_repository

            archive = await asyncio.to_thread(cpp_repository.audit_tasks, set(owner_ids))
        for application in archive:
            task_id = str(application.get("application_task_id") or application.get("task_id") or "")
            owner = int(application.get("owner_admin_id") or 0)
            primary_id = _task_xianyu_order_id(application)
            key = (source, task_id, owner, primary_id)
            if key in archived_keys and _task_matches_campaign_scopes(
                {**application, "_reconciliation_business": source}, campaign_scopes
            ):
                existing_orders.add((owner, primary_id))
                existing_orders.update((owner, link["order_id"]) for link in supplemental[key])

    matched_orders: list[dict] = []
    order_facts: dict[tuple[int, str], tuple[str, int]] = {}
    errors: list[dict] = []
    fully_queried_owner_ids: set[int] = set()
    truncated = False
    for owner_admin_id in owner_ids:
        async with _session_operation_lock(repository, owner_admin_id):
            try:
                cookies = repository.load_cookies(owner_admin_id)
            except XianyuSessionExpired as exc:
                cleared = _confirm_expired_session(repository, owner_admin_id, exc)
                errors.append({
                    "owner_admin_id": owner_admin_id,
                    "message": _session_expiry_message(cleared),
                })
                continue
            if not cookies:
                errors.append({
                    "owner_admin_id": owner_admin_id,
                    "message": "该代理尚未扫码登录闲鱼账号",
                })
                continue

            client = _client_from_cookie_records(cookies)
            try:
                try:
                    fetched = await _fetch_merchant_orders(client, status, parse_order=_parse_shipping_order)
                except XianyuSessionExpired:
                    recovered = await _renew_session_client(repository, owner_admin_id, client, cookies, recovery=True)
                    if recovered is None:
                        raise
                    cookies = _cookie_records(client)
                    fetched = await _fetch_merchant_orders(client, status, parse_order=_parse_shipping_order)
                truncated = truncated or bool(fetched.get("truncated"))
                owner_orders: list[dict] = []
                for order in fetched.get("orders") or []:
                    buyer = str(order.get("buyer") or "")
                    quantity = order.get("purchase_quantity")
                    if buyer.isdigit() and buyer != "0" and quantity:
                        order_facts[(owner_admin_id, order["order_id"])] = (buyer, quantity)
                    if str(order.get("item_id") or "") != item_id:
                        continue
                    owner_orders.append({
                        **{field: order[field] for field in ("order_id", "item_id", "status", "status_text", "created_at") if field in order},
                        "spec_name": str(order.get("spec_name") or "").strip(),
                        "spec_value": str(order.get("spec_value") or "").strip(),
                        "owner_admin_id": owner_admin_id,
                    })

                # 卖家订单列表不一定返回 skuInfo。默认只补查最终会展示的缺失订单；
                # 选择规格后需补齐全部候选订单，确保规格过滤和统计口径一致。
                orders_needing_spec = [
                    order for order in owner_orders
                    if (
                        selected_specs
                        or (
                            owner_admin_id,
                            str(order.get("order_id") or ""),
                        ) not in existing_orders
                    )
                    and not (order.get("spec_name") or order.get("spec_value"))
                ]
                semaphore = asyncio.Semaphore(_PRICE_QUERY_CONCURRENCY)

                async def enrich_spec(order: dict) -> None:
                    async with semaphore:
                        try:
                            order.update(await _fetch_order_spec(
                                client,
                                str(order.get("order_id") or ""),
                            ))
                        except (XianyuSessionExpired, XianyuUpstreamError, httpx.HTTPError) as exc:
                            log.info(
                                "读取闲鱼订单 %s 规格失败，保留空规格: %s",
                                order.get("order_id"),
                                exc,
                            )

                if orders_needing_spec:
                    await asyncio.gather(*(enrich_spec(order) for order in orders_needing_spec))
                matched_orders.extend(owner_orders)
                if not fetched.get("truncated"):
                    fully_queried_owner_ids.add(owner_admin_id)
                session = sessions.get(owner_admin_id) or {}
                repository.save_session(
                    str(session.get("account_name") or "闲鱼账号"),
                    str(session.get("account_id") or ""),
                    _cookie_records(client),
                    owner_admin_id,
                    expected_cookies=cookies,
                )
            except XianyuSessionExpired as exc:
                cleared = _handle_price_session_expiry(repository, owner_admin_id, exc, confirm=True, expected_cookies=cookies)
                errors.append({
                    "owner_admin_id": owner_admin_id,
                    "message": _session_expiry_message(cleared),
                })
            except (XianyuUpstreamError, httpx.HTTPError) as exc:
                errors.append({
                    "owner_admin_id": owner_admin_id,
                    "message": _public_order_error(exc),
                })
            finally:
                await client.aclose()

    matched_orders.sort(
        key=lambda item: (str(item.get("created_at") or ""), str(item.get("order_id") or "")),
        reverse=True,
    )
    all_matched_orders = matched_orders
    all_missing_orders = [
        order for order in all_matched_orders
        if (int(order["owner_admin_id"]), str(order["order_id"])) not in existing_orders
    ]
    spec_options = sorted({
        (
            str(order.get("spec_name") or "").strip(),
            str(order.get("spec_value") or "").strip(),
        )
        for order in all_missing_orders
    }, key=lambda spec: (bool(spec[0] or spec[1]), spec[0], spec[1]))
    if selected_specs:
        matched_orders = [
            order for order in all_matched_orders
            if (
                str(order.get("spec_name") or "").strip(),
                str(order.get("spec_value") or "").strip(),
            ) in selected_specs
        ]
    existing_count = sum(
        (int(order["owner_admin_id"]), str(order["order_id"])) in existing_orders
        for order in matched_orders
    )
    missing_orders = [
        order for order in matched_orders
        if (int(order["owner_admin_id"]), str(order["order_id"])) not in existing_orders
    ]
    actual_orders = {
        (int(order["owner_admin_id"]), str(order["order_id"]))
        for order in all_matched_orders
    }
    unmatched_applications = [
        application for application in scoped_applications
        if int(application["owner_admin_id"]) in fully_queried_owner_ids
        and (
            int(application["owner_admin_id"]),
            str(application["order_id"]),
        ) not in actual_orders
    ]
    suggestions, recommended = suggest_links(link_candidates, order_facts, all_missing_orders)
    visible_keys = {f'{row["owner_admin_id"]}:{row["order_id"]}' for row in missing_orders}
    return {
        "business": business,
        "item_id": item_id,
        "status": status,
        "matched_count": len(matched_orders),
        "existing_count": existing_count,
        "missing_count": len(missing_orders),
        "missing_orders": missing_orders,
        "spec_options": [
            {
                "name": name,
                "value": value,
                "label": " / ".join(part for part in (name, value) if part) or "—",
                **({"unspecified": True} if not (name or value) else {}),
            }
            for name, value in spec_options
        ],
        "unmatched_application_count": len(unmatched_applications),
        "unmatched_applications": unmatched_applications,
        "link_candidates": link_candidates,
        "link_suggestions": {key: value for key, value in suggestions.items() if key in visible_keys},
        "link_recommendations": {key: value for key, value in recommended.items() if key in visible_keys},
        "queried_owner_ids": owner_ids,
        "errors": errors,
        "truncated": truncated,
    }


@router.post("/orders/link-application")
async def xianyu_link_application_order(body: dict, request: Request):
    from .. import api as dispatcher
    from ..cpp_business.router import repository as cpp_repository
    from .xianyu_application_links import save_link
    from .xianyu_broadcast import _seller_session
    from .xianyu_shipping import _get_order

    user = _request_admin(request)
    business = str(body.get("business") or "")
    task_id = str(body.get("task_id") or "").strip()
    primary_id = str(body.get("primary_order_id") or "").strip()
    order_id = str(body.get("order_id") or "").strip()
    item_id = str(body.get("item_id") or "").strip()
    if (business not in {"bilibili", "cpp"} or not task_id or not _ITEM_ID_RE.fullmatch(item_id)
            or primary_id == order_id or not all(re.fullmatch(r"[0-9]{12,24}", value) for value in (primary_id, order_id))):
        raise HTTPException(400, "请选择有效的闲鱼订单和已有申请")
    lookup = cpp_repository.task if business == "cpp" else dispatcher._find_public_task
    task = await asyncio.to_thread(lookup, task_id)
    owner = int(task.get("owner_admin_id") or 0)
    if not owner or not _can_manage_owner(user, owner):
        raise HTTPException(404, "申请不存在或无权补关联")
    if _task_xianyu_order_id(task) != primary_id:
        raise HTTPException(409, "申请的原订单号已变化，请重新查询")
    repo = _repository_for(user)
    async with _seller_session(repo, owner) as (client, seller, _):
        primary = await _get_order(client, primary_id)
        order = await _get_order(client, order_id)
    if not primary or not order or order["item_id"] != item_id:
        raise HTTPException(409, "无法在该申请所属的闲鱼账号中核对两笔订单")
    if primary["buyer"] != order["buyer"] or not order["buyer"].isdigit() or order["buyer"] in {"0", seller}:
        raise HTTPException(409, "仅支持补关联同一闲鱼买家的订单")
    if not primary["purchase_quantity"] or not order["purchase_quantity"]:
        raise HTTPException(409, "无法核对这两笔闲鱼订单的购买张数")

    def persist():
        latest = lookup(task_id)
        if int(latest.get("owner_admin_id") or 0) != owner or _task_xianyu_order_id(latest) != primary_id:
            raise HTTPException(409, "申请关联已变化，请重新查询")
        if dispatcher._store is None:
            raise HTTPException(503, "抢票记录暂不可用")
        if (dispatcher._store.get_refund_applications([order_id]) or cpp_repository.refund_tasks([order_id])
                or any(_task_xianyu_order_id(row) == order_id for row in dispatcher._public_task_snapshot())):
            raise HTTPException(409, "该订单已有申请，请重新查询")
        return save_link(repo, business=business, task_id=task_id, owner=owner, primary=primary,
                         order=order, capacity=_application_ticket_count(latest), actor=int(user["id"]))

    saved = await asyncio.to_thread(persist)
    return {"status": "saved" if saved else "unchanged", "order_id": order_id}


@router.post("/orders/prices")
async def xianyu_order_prices(body: dict, request: Request):
    user = _request_admin(request)
    raw_order_ids = body.get("order_ids")
    if not isinstance(raw_order_ids, list):
        raise HTTPException(400, "order_ids 必须是订单号数组")
    order_ids = list(dict.fromkeys(
        str(value or "").strip() for value in raw_order_ids if str(value or "").strip()
    ))
    if len(order_ids) > _MAX_PRICE_ORDER_IDS:
        raise HTTPException(400, f"单次最多查询 {_MAX_PRICE_ORDER_IDS} 个闲鱼订单")
    business = body.get("business", "bilibili")
    if business == "cpp":
        allowed_owners = await asyncio.to_thread(_visible_cpp_success_xianyu_owners, user)
    elif business == "bilibili":
        allowed_owners = await asyncio.to_thread(_visible_success_xianyu_owners, user)
    else:
        raise HTTPException(400, "票务业务类型不正确")
    if any(order_id not in allowed_owners for order_id in order_ids):
        raise HTTPException(404, "成功订单不存在")
    # 已授权的历史占位值按行提示，不能让它阻断其他正常订单的整批刷新。
    invalid_prices = {
        order_id: _invalid_order_price(order_id)
        for order_id in order_ids if not _ORDER_ID_RE.fullmatch(order_id)
    }
    valid_order_ids = [order_id for order_id in order_ids if order_id not in invalid_prices]
    repository = _repository_for(user)
    cached = repository.cached_prices(valid_order_ids)
    force = body.get("force") is True
    cached_only = body.get("cached_only") is True
    now = int(time.time())
    query_ids = [] if cached_only else [
        order_id
        for order_id in valid_order_ids
        if force or (
            now - int(cached.get(order_id, {}).get("query_checked_at") or 0) >= _QUERY_RETRY_SECONDS
            and (
                order_id not in cached
                or cached[order_id].get("error")
                or cached[order_id].get("quantity_checked") is False
                or not str(cached[order_id].get("status_text") or "").strip()
                or now - int(cached[order_id].get("queried_at") or 0) >= _PRICE_CACHE_SECONDS
            )
        )
    ]
    grouped_query_ids: dict[int, list[str]] = {}
    queried_sessions: dict[int, list[dict]] = {}
    mismatch_errors: dict[str, str] = {}
    for order_id in query_ids:
        grouped_query_ids.setdefault(allowed_owners[order_id], []).append(order_id)

    for owner_admin_id, owner_order_ids in grouped_query_ids.items():
        async with _session_operation_lock(repository, owner_admin_id):
            try:
                cookies = repository.load_cookies(owner_admin_id)
            except XianyuSessionExpired as exc:
                cleared = _handle_price_session_expiry(
                    repository,
                    owner_admin_id,
                    exc,
                    confirm=force,
                )
                for order_id in owner_order_ids:
                    existing = cached.get(order_id)
                    cached[order_id] = {
                        **(existing or {"order_id": order_id, "cached": False}),
                        "error": _session_expiry_message(cleared),
                        "stale": bool(existing),
                    }
                continue
            if not cookies:
                for order_id in owner_order_ids:
                    existing = cached.get(order_id)
                    cached[order_id] = {
                        **(existing or {"order_id": order_id, "cached": False}),
                        "error": "该订单所属代理尚未扫码登录闲鱼账号",
                        "stale": bool(existing),
                    }
                continue

            queried_sessions[owner_admin_id] = cookies
            client = _client_from_cookie_records(cookies)
            # 同一闲鱼登录态只允许两路查询；不同管理员也逐组处理，避免整体触发风控。
            semaphore = asyncio.Semaphore(_PRICE_QUERY_CONCURRENCY)
            expiry_error: XianyuSessionExpired | None = None
            session_cleared = False

            async def fetch(order_id: str) -> tuple[str, dict | Exception]:
                async with semaphore:
                    try:
                        return order_id, await _fetch_order_price(client, order_id)
                    except Exception as exc:  # noqa: BLE001 - 每个订单单独降级
                        return order_id, exc

            try:
                account, cookies = await _verify_with_recovery(repository, owner_admin_id, client, cookies)
                queried_sessions[owner_admin_id] = cookies
                fetched = await asyncio.gather(*(fetch(order_id) for order_id in owner_order_ids))
                expired_ids = [order_id for order_id, value in fetched if isinstance(value, XianyuSessionExpired)]
                if expired_ids:
                    recovered = await _renew_session_client(repository, owner_admin_id, client, cookies, recovery=True)
                    if recovered is not None:
                        account = recovered
                        cookies = _cookie_records(client)
                        queried_sessions[owner_admin_id] = cookies
                        retried = dict(await asyncio.gather(*(fetch(order_id) for order_id in expired_ids)))
                        fetched = [(order_id, retried.get(order_id, value)) for order_id, value in fetched]
                    else:
                        # 恢复在冷却期内时，仍区分账号失效与单个订单接口异常。
                        account = await _verify_account(client)
                for order_id, value in fetched:
                    if isinstance(value, XianyuSessionExpired):
                        value = XianyuUpstreamError("闲鱼账号验证正常，但该订单暂时无法读取，请稍后重试")
                    if isinstance(value, Exception):
                        if isinstance(value, XianyuOrderMismatch):
                            mismatch_errors[order_id] = str(value)
                        existing = cached.get(order_id)
                        cached[order_id] = {
                            **(existing or {"order_id": order_id, "cached": False}),
                            "error": _public_order_error(value),
                            "stale": bool(existing),
                        }
                        continue
                    cached[order_id] = repository.save_price({**value, "verification_owner_id": owner_admin_id})
                repository.save_session(
                    account["account_name"],
                    account["account_id"],
                    _cookie_records(client),
                    owner_admin_id,
                    expected_cookies=cookies,
                )
                queried_sessions[owner_admin_id] = _cookie_records(client)
            except XianyuSessionExpired as exc:
                expiry_error = exc
                session_cleared = _handle_price_session_expiry(
                    repository,
                    owner_admin_id,
                    exc,
                    confirm=force,
                    expected_cookies=cookies,
                )
            except (XianyuUpstreamError, httpx.HTTPError) as exc:
                recorder = getattr(repository, "record_session_check", None)
                if callable(recorder):
                    recorder(owner_admin_id, "pending", _public_order_error(exc), expected_cookies=cookies)
                for order_id in owner_order_ids:
                    existing = cached.get(order_id)
                    cached[order_id] = {
                        **(existing or {"order_id": order_id, "cached": False}),
                        "error": _public_order_error(exc),
                        "stale": bool(existing),
                    }
            finally:
                await client.aclose()

            if expiry_error is not None:
                for order_id in owner_order_ids:
                    existing = cached.get(order_id)
                    cached[order_id] = {
                        **(existing or {"order_id": order_id, "cached": False}),
                        "error": _session_expiry_message(session_cleared),
                        "stale": bool(existing),
                    }
    save_error = getattr(repository, "save_query_error", None)
    if callable(save_error):
        for order_id in query_ids:
            if cached.get(order_id, {}).get("error"):
                owner_admin_id = allowed_owners[order_id]
                saved = save_error(order_id, cached[order_id]["error"], owner_admin_id=owner_admin_id, expected_cookies=queried_sessions.get(owner_admin_id))
                if saved:
                    cached[order_id]["query_checked_at"] = int(time.time())
                    if order_id in mismatch_errors:
                        repository.save_revenue_order_issue(owner_admin_id, order_id, mismatch_errors[order_id])
                else:
                    cached[order_id] = repository.cached_prices([order_id]).get(order_id, {"order_id": order_id, "cached": False})
    cached = _effective_prices(repository, cached, valid_order_ids)
    cached.update(invalid_prices)
    return {
        "session": repository.status(int(user["id"])),
        "orders": [
            {**(cached.get(order_id) or {"order_id": order_id, "cached": False}), "owner_admin_id": allowed_owners[order_id]}
            for order_id in order_ids
        ],
    }


@router.post("/orders/{order_id}/actual-revenue")
def xianyu_actual_revenue_report(order_id: str, body: dict, request: Request):
    user = _request_admin(request)
    order_id = str(order_id or "").strip()
    if not _ORDER_ID_RE.fullmatch(order_id):
        raise HTTPException(400, "闲鱼订单号格式不正确")
    allowed_owners = _visible_success_xianyu_owners(user)
    if order_id not in allowed_owners:
        raise HTTPException(404, "成功订单不存在")
    if not _can_manage_owner(user, allowed_owners[order_id]):
        raise HTTPException(403, "只能上报本人名下订单的实际金额")

    amount_cents = _actual_amount_cents(body.get("amount_yuan"))
    note = str(body.get("note") or "").strip()
    if len(note) > 200:
        raise HTTPException(400, "差异说明不能超过 200 个字符")
    repository = _repository_for(user)
    evidence_name = ""
    evidence_mime = ""
    evidence_content = b""
    if body.get("evidence_data_url"):
        evidence_name = os.path.basename(
            str(body.get("evidence_name") or "实际金额凭证")
        ).strip()[:120] or "实际金额凭证"
        evidence_mime, evidence_content = _decode_evidence_data_url(
            body.get("evidence_data_url")
        )
    elif body.get("evidence_report_id"):
        previous_id = _safe_report_id(body.get("evidence_report_id"))
        previous = repository.actual_report_evidence(previous_id) if previous_id else None
        if not previous or previous["order_id"] != order_id:
            raise HTTPException(400, "原图片凭证不存在或不属于当前订单，请重新选择图片")
        evidence_mime = previous["evidence_mime"]
        evidence_content = previous["content"]
        evidence_name = previous["evidence_name"]

    report = repository.save_actual_report(
        order_id=order_id,
        order_owner_admin_id=int(allowed_owners[order_id]),
        amount_cents=amount_cents,
        evidence_mime=evidence_mime,
        evidence_name=evidence_name,
        evidence_content=evidence_content,
        note=note,
        reporter_admin_id=int(user["id"]),
        reporter_name=str(user.get("username") or f"代理 #{user['id']}"),
    )
    _record_admin_operation(
        "xianyu_actual_revenue_reported",
        label=order_id,
        detail=f"{report['reporter_name']} 上报实际收益 ¥{report['amount_yuan']}",
        owner_admin_id=int(allowed_owners[order_id]),
    )
    prices = _effective_prices(
        repository,
        repository.cached_prices([order_id]),
        [order_id],
    )
    log.info(
        "管理员 %s 已上报闲鱼订单 %s 的实际收益",
        user.get("id"),
        order_id,
    )
    return {"status": "saved", "report": report, "order": prices[order_id]}


@router.post("/orders/correct-id")
def xianyu_correct_order_id(body: dict, request: Request):
    """只更正当前活动、代理及选定批次的订单关联，不搬移旧订单金额。"""
    from .. import api as api_module
    from ..public_state_repository import JsonPublicTaskRepository

    user = _request_admin(request)
    old_id = str(body.get("old_order_id") or "").strip()
    new_id = str(body.get("new_order_id") or "").strip()
    if not old_id:
        raise HTTPException(400, "原订单号不能为空")
    if not re.fullmatch(r"[0-9]{12,24}", new_id):
        raise HTTPException(400, "请输入 12–24 位数字的闲鱼订单号")
    try:
        project_id = int(body.get("project_id") or 0)
        owner_id = int(body.get("owner_admin_id") or 0)
        deadline = int(body["deadline"]) if body.get("deadline") is not None else None
    except (ValueError, TypeError):
        raise HTTPException(400, "活动或代理参数不正确") from None
    if project_id <= 0 or owner_id <= 0:
        raise HTTPException(400, "请选择活动与代理")
    if not _can_manage_owner(user, owner_id):
        raise HTTPException(403, "只能修改本人名下订单的订单号")
    audit = _audit_snapshot_for_user(user, limit=None)
    applications = [row for row in audit["applications"] if (
        int(row.get("project_id") or 0) == project_id
        and int(row.get("owner_admin_id") or 0) == owner_id
        and str(row.get("xianyu_order_id") or "").strip() == old_id
        and (deadline is None or round(float(row.get("deadline") or 0)) == deadline)
    )]
    allowed = _visible_success_xianyu_owners(user, attempts=audit["results"], applications=applications)
    task_ids = {row["application_task_id"] for row in applications}
    if old_id not in allowed and not any(
        row.get("application_task_id") in task_ids
        for row in _revenue_success_rows_for_user(user)
    ):
        raise HTTPException(404, "当前范围内的成功订单不存在，请刷新后重试")
    if old_id == new_id:
        return {"status": "unchanged", "order_id": new_id, "updated_applications": 0}
    task_ids = sorted(task_ids)
    store = api_module._store
    if store is None:
        raise HTTPException(503, "审计存储暂不可用")
    try:
        count = store.correct_application_order_ids(task_ids, old_id, new_id, owner_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not hasattr(store, "_correct_runtime_order_ids"):
        # 文件后端用于本地开发；生产 PostgreSQL 已在上面的同一事务内同步。
        repository = JsonPublicTaskRepository(api_module.PUBLIC_TASKS_PATH)
        for task_id in task_ids:
            def update(task):
                if _task_xianyu_order_id(task) != old_id:
                    return False
                task["xianyu_order_id"] = new_id
                if isinstance(task.get("assign_body"), dict):
                    task["assign_body"]["xianyu_order_id"] = new_id
                return True
            repository.mutate_task(task_id, update)
    _record_admin_operation(
        "xianyu_order_id_corrected", label=new_id, owner_admin_id=owner_id,
        detail=f"管理员 {user['id']} 更正活动 {project_id} 闲鱼订单号 {old_id or '未填写'} → {new_id}，关联 {count} 条申请",
    )
    api_module._read_cache.invalidate("audit_snapshot")
    api_module._read_cache.invalidate("revenue_success")
    return {"status": "saved", "order_id": new_id, "updated_applications": count}


def _authorized_actual_revenue_evidence(report_id: int, request: Request) -> dict:
    user = _request_admin(request)
    repository = _repository_for(user)
    evidence = repository.actual_report_evidence(report_id)
    if not evidence:
        raise HTTPException(404, "实际金额凭证不存在")
    allowed_owners = _visible_success_xianyu_owners(user)
    if evidence["order_id"] not in allowed_owners:
        raise HTTPException(404, "实际金额凭证不存在")
    return evidence


@router.get("/orders/actual-revenue/{report_id}/evidence")
def xianyu_actual_revenue_evidence(report_id: int, request: Request):
    evidence = _authorized_actual_revenue_evidence(report_id, request)
    return {
        "report_id": int(evidence["id"]),
        "order_id": evidence["order_id"],
        "name": evidence["evidence_name"],
        "mime_type": evidence["evidence_mime"],
        "data_base64": base64.b64encode(evidence["content"]).decode("ascii"),
    }


@router.get("/orders/actual-revenue/{report_id}/evidence/content")
def xianyu_actual_revenue_evidence_content(report_id: int, request: Request):
    """直接返回图片字节，避免 Base64 与 JSON 带来的体积和解码开销。"""
    evidence = _authorized_actual_revenue_evidence(report_id, request)
    content = evidence["content"]
    return Response(
        content=content,
        media_type=evidence["evidence_mime"],
        headers={
            "Cache-Control": "private, max-age=86400, immutable",
            "ETag": f'"{hashlib.sha256(content).hexdigest()}"',
            "Vary": "Authorization, X-Admin-Perspective",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/orders/{order_id}/actual-revenue")
def xianyu_actual_revenue_remove(order_id: str, request: Request):
    user = _request_admin(request)
    order_id = str(order_id or "").strip()
    if not _ORDER_ID_RE.fullmatch(order_id):
        raise HTTPException(400, "闲鱼订单号格式不正确")
    allowed_owners = _visible_success_xianyu_owners(user)
    if order_id not in allowed_owners:
        raise HTTPException(404, "成功订单不存在")
    owner_admin_id = int(allowed_owners[order_id])
    if not _can_manage_owner(user, owner_admin_id):
        raise HTTPException(403, "只能移除本人名下订单的人工上报")

    repository = _repository_for(user)
    actor_name = str(user.get("username") or f"代理 #{user['id']}")
    removed = repository.remove_actual_reports(
        order_id=order_id,
        order_owner_admin_id=owner_admin_id,
        removed_by_admin_id=int(user["id"]),
        removed_by_name=actor_name,
    )
    if not removed["removed_reports"]:
        raise HTTPException(404, "该订单没有可移除的人工上报")
    _record_admin_operation(
        "xianyu_actual_revenue_removed",
        label=order_id,
        detail=f"{actor_name} 移除人工收益上报",
        owner_admin_id=owner_admin_id,
    )
    prices = _effective_prices(
        repository,
        repository.cached_prices([order_id]),
        [order_id],
    )
    order = prices.get(order_id) or {
        "order_id": order_id,
        "cached": False,
        "amount_source": "xianyu",
    }
    log.info("管理员 %s 已移除闲鱼订单 %s 的人工收益上报", user.get("id"), order_id)
    return {"status": "removed", "removed": removed, "order": order}


from .xianyu_broadcast import broadcast_router
from .xianyu_shipping import shipping_router
from .xianyu_refund import refund_router
from .xianyu_reviews import review_router
from .xianyu_revenue_checks import router as revenue_check_router

router.include_router(broadcast_router)
router.include_router(shipping_router)
router.include_router(refund_router)
router.include_router(review_router)
router.include_router(revenue_check_router)
register_api_router(router)
