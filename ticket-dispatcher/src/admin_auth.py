"""管理端账号鉴权。

安全边界：
- Access Token 是短时 HMAC-SHA256 JWT，仅放在前端内存并通过 Authorization 发送。
- Refresh Token 是高熵随机串，仅放 HttpOnly Cookie；服务端只保存 SHA-256 摘要并每次刷新轮换。
- 邮箱验证码、GeeTest 流水和刷新会话均为一次性，密码使用 Argon2id 单向哈希。
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import smtplib
import sqlite3
import ssl
import threading
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Iterator

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from Crypto.Cipher import AES
from fastapi import APIRouter, HTTPException, Request, Response

from .paths import ADMIN_AUTH_DB_PATH, ADMIN_AUTH_SECRET_PATH
from .state_backend import postgres_enabled

log = logging.getLogger("admin_auth")


USERNAME_RE = re.compile(r"^[\u3400-\u9fffA-Za-z0-9_.-]{2,20}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}$")
CLIENT_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{6,32}$")
INVITATION_CODE_RE = re.compile(r"^(?=.*[A-Z])(?=.*[0-9])[A-Z0-9]{6}$")
WEB_PRESENCE_CLIENT_RE = re.compile(r"^[A-Za-z0-9_-]{8,96}$")
INVITATION_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
INVITATION_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"
INVITATION_DIGITS = "23456789"


def _bounded_env_int(
    name: str,
    default: int,
    *,
    minimum: int,
    maximum: int | None = None,
) -> int:
    try:
        value = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        value = default
    value = max(minimum, value)
    return min(maximum, value) if maximum is not None else value


PUSH_ACTIONS = {
    "server_chan", "pushplus", "bark", "ntfy", "gotify", "ob11", "milky",
}
# 数据库中的 admin 兼容表示代理身份：parent_admin_id 为空是一级代理，
# 指向一级代理时是二级代理。这样现有普通管理员无需重写角色即可平滑升级。
ROLES = {"admin", "super_admin"}
ADMIN_PERSPECTIVE_HEADER = "x-admin-perspective"
LEVEL_ONE_PERSPECTIVE = "level_one"
REFRESH_COOKIE = "__Host-td_admin_refresh"
CSRF_COOKIE = "__Host-td_admin_csrf"
LEGACY_REFRESH_COOKIE = "td_admin_refresh"
LEGACY_CSRF_COOKIE = "td_admin_csrf"
GEETEST4_SCRIPT_URL = "https://static.geetest.com/v4/gt4.js"
PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128
LOGIN_FAILURE_WINDOW = 15 * 60
LOGIN_MAX_FAILURES = 5
LOGIN_LOCK_SECONDS = 5 * 60
WEB_PRESENCE_LEASE_SECONDS = 25
WEB_PRESENCE_RETENTION_SECONDS = 7 * 24 * 60 * 60
PUBLIC_AUTH_FAILURE_WINDOW = _bounded_env_int(
    "PUBLIC_AUTH_FAILURE_WINDOW_SECONDS", 15 * 60, minimum=60
)
PUBLIC_AUTH_FAILURE_LIMIT = _bounded_env_int(
    "PUBLIC_AUTH_FAILURE_LIMIT", 8, minimum=3, maximum=100
)
PUBLIC_AUTH_LOCK_SECONDS = _bounded_env_int(
    "PUBLIC_AUTH_LOCK_SECONDS", 15 * 60, minimum=60
)
PUBLIC_AUTH_GRANT_TTL = _bounded_env_int(
    "PUBLIC_AUTH_GRANT_TTL_SECONDS", 10 * 60, minimum=60, maximum=15 * 60
)
_geetest4_script_cache = ""
_geetest4_script_lock = threading.Lock()
_password_hasher = PasswordHasher(
    time_cost=2,
    memory_cost=19 * 1024,
    parallelism=1,
    hash_len=32,
    salt_len=16,
)


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    if not isinstance(value, str) or not value or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise binascii.Error("invalid base64url")
    decoded = base64.b64decode(
        value + "=" * (-len(value) % 4),
        altchars=b"-_",
        validate=True,
    )
    # Python 解码器会忽略末字符未使用的填充位。JWT 必须只接受规范编码，
    # 否则不同 token 文本可能表示完全相同的签名字节。
    if _b64url(decoded) != value:
        raise binascii.Error("non-canonical base64url")
    return decoded


def _token_digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _now() -> int:
    return int(time.time())


def _load_or_create_secret(path: str) -> bytes:
    configured = os.environ.get("ADMIN_AUTH_SECRET", "").strip()
    if configured:
        if len(configured) < 32:
            raise RuntimeError("ADMIN_AUTH_SECRET 至少需要 32 个字符")
        return configured.encode("utf-8")

    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        fd = os.open(path, flags)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "rb") as stream:
            secret = stream.read().strip()
        if len(secret) < 32:
            raise RuntimeError("admin_auth.key 内容无效")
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


def _password_hash(password: str, *, salt: bytes | None = None) -> str:
    del salt  # 兼容旧测试调用；Argon2id 每次自行生成密码学安全随机盐。
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        raise ValueError(
            f"密码长度必须为 {PASSWORD_MIN_LENGTH}–{PASSWORD_MAX_LENGTH} 位"
        )
    return _password_rehash_verified_legacy(password)


def _password_rehash_verified_legacy(password: str) -> str:
    """升级已验证的旧哈希，不用新密码策略阻断现有账号登录。"""
    return _password_hasher.hash(password)


def _password_verify(password: str, encoded: str) -> bool:
    if encoded.startswith("$argon2id$"):
        try:
            return bool(_password_hasher.verify(encoded, password))
        except (VerificationError, InvalidHashError):
            return False

    # 旧账号仍可登录；成功登录后会透明升级为 Argon2id。
    try:
        algorithm, n, r, p, salt, expected = encoded.split("$")
        if algorithm != "scrypt":
            return False
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=_b64url_decode(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=32,
            maxmem=64 * 1024 * 1024,
        )
        return hmac.compare_digest(actual, _b64url_decode(expected))
    except (ValueError, TypeError, binascii.Error):
        return False


def _password_needs_rehash(encoded: str) -> bool:
    if not encoded.startswith("$argon2id$"):
        return True
    try:
        return _password_hasher.check_needs_rehash(encoded)
    except InvalidHashError:
        return True


@dataclass(frozen=True)
class SessionTokens:
    access_token: str
    refresh_token: str
    csrf_token: str
    expires_in: int
    refresh_expires_in: int
    remember_password: bool
    user: dict[str, Any]


class AdminAuthService:
    def __init__(
        self,
        db_path: str = ADMIN_AUTH_DB_PATH,
        *,
        secret: bytes | None = None,
        access_ttl: int = 600,
        refresh_ttl: int = 30 * 24 * 60 * 60,
        cookie_secure: bool | None = None,
        send_email=None,
        verify_geetest=None,
    ):
        self.db_path = db_path
        self.secret = secret or _load_or_create_secret(ADMIN_AUTH_SECRET_PATH)
        self.access_ttl = max(60, int(access_ttl))
        self.refresh_ttl = max(300, int(refresh_ttl))
        self.cookie_secure = (
            os.environ.get("ADMIN_AUTH_COOKIE_SECURE", "1") != "0"
            if cookie_secure is None
            else cookie_secure
        )
        self._send_email_override = send_email
        self._verify_geetest_override = verify_geetest
        self._lock = threading.RLock()
        self._dummy_password = _password_hash("not-a-real-password-123")
        self._ws_tickets: dict[str, tuple[int, int, int, str]] = {}
        self._public_auth_cleanup_at = 0
        if postgres_enabled():
            from .postgres_admin_runtime import PostgresAdminRuntimeState

            self._runtime_state = PostgresAdminRuntimeState()
        else:
            self._runtime_state = None
        self._init_db()
        self._bootstrap_super_admin()
        self._ensure_invitation_codes()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path, timeout=10)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            # sqlite3.Connection 自身的上下文只提交/回滚，并不会 close；
            # 在高频管理员轮询下会持续泄漏 DB/WAL 文件描述符直到 500。
            with connection:
                yield connection
        finally:
            connection.close()

    def _init_db(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS admin_users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('admin', 'super_admin')),
                    active INTEGER NOT NULL DEFAULT 1,
                    token_version INTEGER NOT NULL DEFAULT 1,
                    failed_login_count INTEGER NOT NULL DEFAULT 0,
                    failed_login_window_started INTEGER,
                    locked_until INTEGER,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    last_login_at INTEGER,
                    last_login_ip TEXT,
                    last_online_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS admin_refresh_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES admin_users(id) ON DELETE CASCADE,
                    family_id TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    csrf_hash TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    revoked_at INTEGER,
                    replaced_by_hash TEXT,
                    user_agent TEXT,
                    ip_address TEXT,
                    persistent INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_admin_refresh_user
                    ON admin_refresh_sessions(user_id);
                CREATE TABLE IF NOT EXISTS admin_web_presence (
                    user_id INTEGER NOT NULL REFERENCES admin_users(id) ON DELETE CASCADE,
                    client_id TEXT NOT NULL,
                    last_seen_at INTEGER NOT NULL,
                    active_until INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (user_id, client_id)
                );
                CREATE INDEX IF NOT EXISTS idx_admin_web_presence_active
                    ON admin_web_presence(user_id, active_until);
                CREATE TABLE IF NOT EXISTS admin_email_codes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    purpose TEXT NOT NULL,
                    username TEXT NOT NULL COLLATE NOCASE,
                    email TEXT NOT NULL COLLATE NOCASE,
                    code_hash TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    used_at INTEGER
                );
                CREATE INDEX IF NOT EXISTS idx_admin_email_lookup
                    ON admin_email_codes(purpose, email, created_at);
                CREATE TABLE IF NOT EXISTS admin_geetest_verifications (
                    lot_number_hash TEXT PRIMARY KEY,
                    verified_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS admin_auth_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at INTEGER NOT NULL,
                    actor_user_id INTEGER,
                    action TEXT NOT NULL,
                    target_user_id INTEGER,
                    ip_address TEXT,
                    detail TEXT
                );
                CREATE TABLE IF NOT EXISTS admin_client_codes (
                    user_id INTEGER PRIMARY KEY REFERENCES admin_users(id) ON DELETE CASCADE,
                    code_hash TEXT NOT NULL UNIQUE,
                    code_ciphertext TEXT,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    version INTEGER NOT NULL DEFAULT 1,
                    updated_at INTEGER NOT NULL,
                    updated_by INTEGER REFERENCES admin_users(id) ON DELETE SET NULL
                );
                CREATE TABLE IF NOT EXISTS admin_invitation_codes (
                    user_id INTEGER PRIMARY KEY REFERENCES admin_users(id) ON DELETE CASCADE,
                    code_hash TEXT NOT NULL UNIQUE,
                    code_ciphertext TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS public_authorization_failures (
                    client_hash TEXT PRIMARY KEY,
                    failed_count INTEGER NOT NULL DEFAULT 0,
                    window_started INTEGER NOT NULL,
                    locked_until INTEGER,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS admin_push_settings (
                    user_id INTEGER PRIMARY KEY REFERENCES admin_users(id) ON DELETE CASCADE,
                    push_config TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                """
            )
            refresh_columns = {
                row["name"]
                for row in db.execute(
                    "PRAGMA table_info(admin_refresh_sessions)"
                ).fetchall()
            }
            if "persistent" not in refresh_columns:
                db.execute(
                    """
                    ALTER TABLE admin_refresh_sessions
                    ADD COLUMN persistent INTEGER NOT NULL DEFAULT 0
                    """
                )
            user_columns = {
                row["name"]
                for row in db.execute("PRAGMA table_info(admin_users)").fetchall()
            }
            if "token_version" not in user_columns:
                db.execute(
                    """
                    ALTER TABLE admin_users
                    ADD COLUMN token_version INTEGER NOT NULL DEFAULT 1
                    """
                )
            if "failed_login_count" not in user_columns:
                db.execute(
                    """
                    ALTER TABLE admin_users
                    ADD COLUMN failed_login_count INTEGER NOT NULL DEFAULT 0
                    """
                )
            if "failed_login_window_started" not in user_columns:
                db.execute(
                    "ALTER TABLE admin_users ADD COLUMN failed_login_window_started INTEGER"
                )
            if "locked_until" not in user_columns:
                db.execute(
                    "ALTER TABLE admin_users ADD COLUMN locked_until INTEGER"
                )
            if "parent_admin_id" not in user_columns:
                db.execute(
                    "ALTER TABLE admin_users ADD COLUMN parent_admin_id INTEGER"
                )
            if "invited_by_admin_id" not in user_columns:
                db.execute(
                    "ALTER TABLE admin_users ADD COLUMN invited_by_admin_id INTEGER"
                )
            if "last_online_at" not in user_columns:
                db.execute(
                    "ALTER TABLE admin_users ADD COLUMN last_online_at INTEGER"
                )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_admin_users_parent "
                "ON admin_users(parent_admin_id)"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_admin_users_invited_by "
                "ON admin_users(invited_by_admin_id)"
            )
            email_code_columns = {
                row["name"]
                for row in db.execute("PRAGMA table_info(admin_email_codes)").fetchall()
            }
            if "inviter_user_id" not in email_code_columns:
                db.execute(
                    "ALTER TABLE admin_email_codes ADD COLUMN inviter_user_id INTEGER"
                )
            client_code_columns = {
                row["name"]
                for row in db.execute(
                    "PRAGMA table_info(admin_client_codes)"
                ).fetchall()
            }
            if "code_ciphertext" not in client_code_columns:
                db.execute(
                    "ALTER TABLE admin_client_codes ADD COLUMN code_ciphertext TEXT"
                )

    def _bootstrap_super_admin(self) -> None:
        username = os.environ.get("ADMIN_BOOTSTRAP_USERNAME", "").strip()
        email = os.environ.get("ADMIN_BOOTSTRAP_EMAIL", "").strip().lower()
        password = os.environ.get("ADMIN_BOOTSTRAP_PASSWORD", "")
        provided = [bool(username), bool(email), bool(password)]
        if any(provided) and not all(provided):
            raise RuntimeError("超级管理员初始化必须同时配置账号、邮箱和密码")
        if not all(provided):
            return
        self._validate_identity(username, email)
        now = _now()
        with self._lock, self._connect() as db:
            existing = db.execute(
                "SELECT id FROM admin_users WHERE role='super_admin' LIMIT 1"
            ).fetchone()
            if existing:
                return
            password_hash = _password_hash(password)
            db.execute(
                """
                INSERT INTO admin_users
                    (username, email, password_hash, role, active, created_at, updated_at)
                VALUES (?, ?, ?, 'super_admin', 1, ?, ?)
                """,
                (username, email, password_hash, now, now),
            )

    @staticmethod
    def _validate_identity(username: str, email: str) -> tuple[str, str]:
        username = unicodedata.normalize("NFKC", str(username or "").strip())
        email = str(email or "").strip().lower()
        if not USERNAME_RE.fullmatch(username):
            raise HTTPException(400, "用户名需为 2–20 位中英文、数字、点、下划线或短横线")
        if not EMAIL_RE.fullmatch(email):
            raise HTTPException(400, "邮箱格式不正确")
        return username, email

    def _jwt(self, payload: dict[str, Any]) -> str:
        header = {"alg": "HS256", "typ": "JWT"}
        encoded_header = _b64url(json.dumps(header, separators=(",", ":")).encode())
        encoded_payload = _b64url(
            json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
        )
        signing_input = f"{encoded_header}.{encoded_payload}"
        signature = hmac.new(
            self.secret, signing_input.encode("ascii"), hashlib.sha256
        ).digest()
        return f"{signing_input}.{_b64url(signature)}"

    def _verify_jwt(self, token: str, expected_type: str) -> dict[str, Any]:
        try:
            if not isinstance(token, str) or not token or len(token) > 4096:
                raise ValueError
            encoded_header, encoded_payload, encoded_signature = token.split(".")
            signing_input = f"{encoded_header}.{encoded_payload}"
            expected = hmac.new(
                self.secret, signing_input.encode("ascii"), hashlib.sha256
            ).digest()
            supplied = _b64url_decode(encoded_signature)
            if len(supplied) != len(expected) or not hmac.compare_digest(
                expected, supplied
            ):
                raise ValueError
            header = json.loads(_b64url_decode(encoded_header))
            payload = json.loads(_b64url_decode(encoded_payload))
            if header != {"alg": "HS256", "typ": "JWT"}:
                raise ValueError
            if payload.get("iss") != "ticket-dispatcher":
                raise ValueError
            if payload.get("aud") != "ticket-dispatcher-admin":
                raise ValueError
            if payload.get("typ") != expected_type:
                raise ValueError
            now = _now()
            issued_at = payload.get("iat")
            expires_at = payload.get("exp")
            if (
                not isinstance(issued_at, int)
                or isinstance(issued_at, bool)
                or not isinstance(expires_at, int)
                or isinstance(expires_at, bool)
                or issued_at > now + 60
                or expires_at <= now
                or expires_at <= issued_at
            ):
                raise ValueError
            subject = payload.get("sub")
            token_version = payload.get("ver")
            if (
                not isinstance(subject, str)
                or not subject.isdigit()
                or int(subject) <= 0
                or payload.get("role") not in ROLES
                or not isinstance(token_version, int)
                or isinstance(token_version, bool)
                or token_version <= 0
                or not isinstance(payload.get("jti"), str)
                or not 8 <= len(payload["jti"]) <= 128
            ):
                raise ValueError
            return payload
        except (
            ValueError,
            TypeError,
            UnicodeDecodeError,
            binascii.Error,
            json.JSONDecodeError,
        ):
            raise HTTPException(401, "登录状态已失效")

    def _public_user(self, row: sqlite3.Row | dict) -> dict[str, Any]:
        keys = set(row.keys()) if hasattr(row, "keys") else set(row)
        parent_admin_id = (
            int(row["parent_admin_id"])
            if "parent_admin_id" in keys and row["parent_admin_id"] is not None
            else None
        )
        invited_by_admin_id = (
            int(row["invited_by_admin_id"])
            if "invited_by_admin_id" in keys and row["invited_by_admin_id"] is not None
            else None
        )
        user = {
            "id": int(row["id"]),
            "username": row["username"],
            "email": row["email"],
            "role": row["role"],
            "active": bool(row["active"]),
            "token_version": int(row["token_version"]),
            "created_at": int(row["created_at"]),
            "last_login_at": row["last_login_at"],
            "last_login_ip": row["last_login_ip"],
            "parent_admin_id": parent_admin_id,
            "agent_level": (
                0 if row["role"] == "super_admin" else (2 if parent_admin_id else 1)
            ),
            "invited_by_admin_id": invited_by_admin_id,
        }
        presence_last_seen = row["last_online_at"] if "last_online_at" in keys else None
        presence_active_until = (
            row["presence_active_until"]
            if "presence_active_until" in keys
            else None
        )
        user["last_online_at"] = int(
            presence_last_seen or row["last_login_at"] or 0
        )
        user["online"] = bool(
            presence_active_until
            and int(presence_active_until) > _now()
        )
        if "parent_admin_name" in keys:
            user["parent_admin_name"] = row["parent_admin_name"]
        if "invited_by_admin_name" in keys:
            user["invited_by_admin_name"] = row["invited_by_admin_name"]
        if "invitation_code_ciphertext" in keys:
            user["invitation_code"] = self._decrypt_invitation_code(
                user["id"], row["invitation_code_ciphertext"]
            )
        if "authorization_code_configured" in keys:
            user["authorization_code_configured"] = bool(
                row["authorization_code_configured"]
            )
            user["authorization_code_enabled"] = bool(
                row["authorization_code_enabled"]
            )
            user["authorization_code_updated_at"] = row[
                "authorization_code_updated_at"
            ]
            ciphertext = row["authorization_code_ciphertext"]
            user["authorization_code"] = (
                self._decrypt_client_code(user["id"], ciphertext)
                if ciphertext
                else None
            )
        return user

    def visible_owner_ids(self, user: dict[str, Any]) -> set[int] | None:
        """返回业务数据可见归属；None 表示超级管理员可见全部。"""
        if user.get("role") == "super_admin":
            return None
        user_id = int(user["id"])
        if user.get("parent_admin_id"):
            return {user_id}
        with self._connect() as db:
            rows = db.execute(
                "SELECT id FROM admin_users WHERE parent_admin_id=?",
                (user_id,),
            ).fetchall()
        return {user_id, *(int(row["id"]) for row in rows)}

    def with_visibility_scope(self, user: dict[str, Any]) -> dict[str, Any]:
        result = dict(user)
        owner_ids = self.visible_owner_ids(result)
        result["visible_owner_ids"] = None if owner_ids is None else sorted(owner_ids)
        return result

    def apply_perspective(
        self,
        user: dict[str, Any],
        perspective: str | None,
    ) -> dict[str, Any]:
        """允许真实超级管理员主动降权为一级代理，绝不允许反向提权。"""
        if (
            str(perspective or "").strip().lower() != LEVEL_ONE_PERSPECTIVE
            or user.get("role") != "super_admin"
        ):
            return user
        effective = dict(user)
        effective.update({
            "actual_role": "super_admin",
            "perspective": LEVEL_ONE_PERSPECTIVE,
            "role": "admin",
            "agent_level": 1,
            "parent_admin_id": None,
        })
        return self.with_visibility_scope(effective)

    def _access_for_user(self, user: dict[str, Any], now: int) -> str:
        return self._jwt(
            {
                "iss": "ticket-dispatcher",
                "aud": "ticket-dispatcher-admin",
                "typ": "access",
                "sub": str(user["id"]),
                "role": user["role"],
                "ver": int(user["token_version"]),
                "iat": now,
                "exp": now + self.access_ttl,
                "jti": secrets.token_urlsafe(12),
            }
        )

    def verify_access(self, token: str) -> dict[str, Any]:
        payload = self._verify_jwt(token, "access")
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM admin_users WHERE id=?", (int(payload["sub"]),)
            ).fetchone()
        if (
            not row
            or not row["active"]
            or row["role"] != payload.get("role")
            or int(row["token_version"]) != payload.get("ver")
        ):
            raise HTTPException(401, "账号已停用或权限已变更")
        return self.with_visibility_scope(self._public_user(row))

    def user_from_request(
        self, request: Request, *, super_admin: bool = False
    ) -> dict[str, Any]:
        authorization = request.headers.get("authorization", "")
        if not authorization.startswith("Bearer "):
            raise HTTPException(401, "请先登录管理端")
        user = self.verify_access(authorization[7:].strip())
        user = self.apply_perspective(
            user,
            request.headers.get(ADMIN_PERSPECTIVE_HEADER),
        )
        if super_admin and user["role"] != "super_admin":
            raise HTTPException(403, "仅超级管理员可以执行此操作")
        return user

    def _code_hash(self, purpose: str, email: str, code: str) -> str:
        return hmac.new(
            self.secret,
            f"{purpose}|{email.lower()}|{code}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    @staticmethod
    def _geetest_credentials(scene: str) -> tuple[str, str]:
        if scene == "register":
            captcha_id = (
                os.environ.get("ADMIN_GEETEST_REGISTER_CAPTCHA_ID", "").strip()
                or os.environ.get("ADMIN_GEETEST_CAPTCHA_ID", "").strip()
            )
            captcha_key = (
                os.environ.get("ADMIN_GEETEST_REGISTER_CAPTCHA_KEY", "").strip()
                or os.environ.get("ADMIN_GEETEST_CAPTCHA_KEY", "").strip()
            )
            return captcha_id, captcha_key
        if scene == "login":
            return (
                os.environ.get("ADMIN_GEETEST_LOGIN_CAPTCHA_ID", "").strip(),
                os.environ.get("ADMIN_GEETEST_LOGIN_CAPTCHA_KEY", "").strip(),
            )
        raise HTTPException(400, "极验场景无效")

    def geetest_config(self, scene: str) -> dict[str, Any]:
        captcha_id, captcha_key = self._geetest_credentials(scene)
        return {
            "scene": scene,
            "configured": bool(captcha_id and captcha_key),
            "captcha_id": captcha_id,
        }

    def _verify_geetest(self, scene: str, payload: dict[str, Any]) -> None:
        fields = {
            key: str((payload or {}).get(key) or "").strip()
            for key in ("lot_number", "captcha_output", "pass_token", "gen_time")
        }
        if any(not value for value in fields.values()):
            raise HTTPException(400, "请先完成极验验证")
        if any(len(value) > 4096 for value in fields.values()):
            raise HTTPException(400, "极验验证参数无效")

        lot_hash = _token_digest(f"{scene}|{fields['lot_number']}")
        with self._connect() as db:
            db.execute(
                "DELETE FROM admin_geetest_verifications WHERE verified_at < ?",
                (_now() - 24 * 60 * 60,),
            )
            if db.execute(
                "SELECT 1 FROM admin_geetest_verifications WHERE lot_number_hash=?",
                (lot_hash,),
            ).fetchone():
                raise HTTPException(400, "极验验证已使用，请重新验证")

        if self._verify_geetest_override:
            verified = bool(self._verify_geetest_override(scene, fields))
        else:
            captcha_id, captcha_key = self._geetest_credentials(scene)
            if not captcha_id or not captcha_key:
                raise HTTPException(503, "极验服务尚未配置")
            sign_token = hmac.new(
                captcha_key.encode("utf-8"),
                fields["lot_number"].encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            try:
                import httpx

                response = httpx.post(
                    "https://gcaptcha4.geetest.com/validate",
                    params={"captcha_id": captcha_id},
                    data={**fields, "sign_token": sign_token},
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    timeout=8,
                )
                response.raise_for_status()
                result = response.json()
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(503, "极验二次校验暂时不可用，请稍后重试") from exc
            verified = result.get("result") == "success"

        if not verified:
            raise HTTPException(400, "极验验证未通过，请重试")
        try:
            with self._connect() as db:
                db.execute(
                    """
                    INSERT INTO admin_geetest_verifications(lot_number_hash, verified_at)
                    VALUES (?, ?)
                    """,
                    (lot_hash, _now()),
                )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(400, "极验验证已使用，请重新验证") from exc

    def _send_email(self, email: str, code: str, purpose: str) -> None:
        if self._send_email_override:
            self._send_email_override(email, code)
            return
        host = os.environ.get("ADMIN_SMTP_HOST", "").strip()
        sender = os.environ.get("ADMIN_SMTP_FROM", "").strip()
        if not host or not sender:
            raise HTTPException(503, "管理员邮箱服务尚未配置")
        port = int(os.environ.get("ADMIN_SMTP_PORT", "587"))
        username = os.environ.get("ADMIN_SMTP_USERNAME", "")
        password = os.environ.get("ADMIN_SMTP_PASSWORD", "")
        use_ssl = os.environ.get("ADMIN_SMTP_SSL", "0") == "1"
        is_reset = purpose == "reset_password"
        message = EmailMessage()
        message["Subject"] = (
            "Ticket Dispatcher 管理端密码重置验证码"
            if is_reset
            else "Ticket Dispatcher 管理端注册验证码"
        )
        message["From"] = sender
        message["To"] = email
        message.set_content(
            (
                f"你正在重置管理端密码，验证码是：{code}\n\n"
                "验证码 10 分钟内有效。若非本人操作，请忽略本邮件。"
                if is_reset
                else f"你的管理端注册验证码是：{code}\n\n"
                "验证码 10 分钟内有效，请勿转发。"
            )
        )
        try:
            if use_ssl:
                smtp = smtplib.SMTP_SSL(
                    host,
                    port,
                    timeout=12,
                    context=ssl.create_default_context(),
                )
            else:
                smtp = smtplib.SMTP(host, port, timeout=12)
            with smtp:
                if not use_ssl:
                    smtp.starttls(context=ssl.create_default_context())
                if username:
                    smtp.login(username, password)
                smtp.send_message(message)
        except (OSError, smtplib.SMTPException) as exc:
            raise HTTPException(503, "验证码邮件发送失败，请稍后重试") from exc

    def request_registration_code(
        self,
        username: str,
        email: str,
        geetest: dict[str, Any],
        invitation_code: str,
    ) -> dict[str, Any]:
        username, email = self._validate_identity(username, email)
        inviter = self._inviter_for_code(invitation_code)
        if not inviter or not inviter["active"]:
            raise HTTPException(400, "邀请码无效")
        self._verify_geetest("register", geetest)
        now = _now()
        with self._connect() as db:
            exists = db.execute(
                "SELECT id FROM admin_users WHERE username=? OR email=?",
                (username, email),
            ).fetchone()
            if exists:
                raise HTTPException(409, "账号或邮箱已注册")
            recent = db.execute(
                """
                SELECT created_at FROM admin_email_codes
                WHERE purpose='register' AND email=?
                ORDER BY created_at DESC LIMIT 1
                """,
                (email,),
            ).fetchone()
            if recent and int(recent["created_at"]) > now - 60:
                raise HTTPException(429, "验证码发送过于频繁，请稍后重试")

        code = f"{secrets.randbelow(1_000_000):06d}"
        code_hash = self._code_hash("register", email, code)
        with self._connect() as db:
            db.execute(
                """
                INSERT INTO admin_email_codes
                    (purpose, username, email, code_hash, created_at, expires_at,
                     inviter_user_id)
                VALUES ('register', ?, ?, ?, ?, ?, ?)
                """,
                (username, email, code_hash, now, now + 600, int(inviter["id"])),
            )
        try:
            self._send_email(email, code, "register")
        except Exception:
            with self._connect() as db:
                db.execute(
                    "DELETE FROM admin_email_codes WHERE code_hash=?", (code_hash,)
                )
            raise
        result = {"status": "sent", "expires_in": 600}
        if os.environ.get("ADMIN_AUTH_DEBUG_EMAIL_CODE") == "1":
            result["debug_code"] = code
        return result

    def request_password_reset_code(
        self, email: str, geetest: dict[str, Any]
    ) -> dict[str, Any]:
        email = str(email or "").strip().lower()
        if not EMAIL_RE.fullmatch(email):
            raise HTTPException(400, "邮箱格式不正确")
        self._verify_geetest("login", geetest)
        now = _now()
        with self._connect() as db:
            user = db.execute(
                "SELECT id, username, active FROM admin_users WHERE email=?",
                (email,),
            ).fetchone()
            recent = db.execute(
                """
                SELECT created_at FROM admin_email_codes
                WHERE purpose='reset_password' AND email=?
                ORDER BY created_at DESC LIMIT 1
                """,
                (email,),
            ).fetchone()
            if recent and int(recent["created_at"]) > now - 60:
                raise HTTPException(429, "验证码发送过于频繁，请稍后重试")

        # 对不存在或已停用的邮箱返回相同结果，避免泄露管理账号是否存在。
        if not user or not user["active"]:
            return {"status": "sent", "expires_in": 600}

        code = f"{secrets.randbelow(1_000_000):06d}"
        code_hash = self._code_hash("reset_password", email, code)
        with self._connect() as db:
            db.execute(
                """
                INSERT INTO admin_email_codes
                    (purpose, username, email, code_hash, created_at, expires_at)
                VALUES ('reset_password', ?, ?, ?, ?, ?)
                """,
                (user["username"], email, code_hash, now, now + 600),
            )
        try:
            self._send_email(email, code, "reset_password")
        except Exception:
            with self._connect() as db:
                db.execute(
                    "DELETE FROM admin_email_codes WHERE code_hash=?", (code_hash,)
                )
            raise
        result = {"status": "sent", "expires_in": 600}
        if os.environ.get("ADMIN_AUTH_DEBUG_EMAIL_CODE") == "1":
            result["debug_code"] = code
        return result

    def reset_password(self, email: str, code: str, password: str) -> None:
        email = str(email or "").strip().lower()
        if not EMAIL_RE.fullmatch(email):
            raise HTTPException(400, "邮箱格式不正确")
        try:
            password_hash = _password_hash(password)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        now = _now()
        with self._lock, self._connect() as db:
            row = db.execute(
                """
                SELECT * FROM admin_email_codes
                WHERE purpose='reset_password' AND email=? AND used_at IS NULL
                ORDER BY created_at DESC LIMIT 1
                """,
                (email,),
            ).fetchone()
            if not row or row["expires_at"] <= now or row["attempts"] >= 5:
                raise HTTPException(400, "邮箱验证码已失效，请重新获取")
            if not hmac.compare_digest(
                row["code_hash"],
                self._code_hash("reset_password", email, str(code)),
            ):
                db.execute(
                    "UPDATE admin_email_codes SET attempts=attempts+1 WHERE id=?",
                    (row["id"],),
                )
                db.commit()
                raise HTTPException(400, "邮箱验证码不正确")
            user = db.execute(
                "SELECT id, active FROM admin_users WHERE email=?", (email,)
            ).fetchone()
            if not user or not user["active"]:
                raise HTTPException(400, "无法重置该账号密码")
            db.execute(
                """
                UPDATE admin_users
                SET password_hash=?, updated_at=?, token_version=token_version+1,
                    failed_login_count=0, failed_login_window_started=NULL,
                    locked_until=NULL
                WHERE id=?
                """,
                (password_hash, now, user["id"]),
            )
            db.execute(
                "UPDATE admin_email_codes SET used_at=? WHERE id=?",
                (now, row["id"]),
            )
            db.execute(
                """
                UPDATE admin_refresh_sessions SET revoked_at=COALESCE(revoked_at, ?)
                WHERE user_id=?
                """,
                (now, user["id"]),
            )
            db.execute(
                """
                INSERT INTO admin_auth_audit
                    (created_at, actor_user_id, action, target_user_id, detail)
                VALUES (?, ?, 'password_reset', ?, 'email_verified')
                """,
                (now, user["id"], user["id"]),
            )

    def register(
        self,
        username: str,
        email: str,
        password: str,
        code: str,
        invitation_code: str,
    ) -> dict[str, Any]:
        username, email = self._validate_identity(username, email)
        inviter = self._inviter_for_code(invitation_code)
        if not inviter or not inviter["active"]:
            raise HTTPException(400, "邀请码无效")
        try:
            password_hash = _password_hash(password)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        now = _now()
        with self._lock, self._connect() as db:
            row = db.execute(
                """
                SELECT * FROM admin_email_codes
                WHERE purpose='register' AND username=? AND email=? AND used_at IS NULL
                ORDER BY created_at DESC LIMIT 1
                """,
                (username, email),
            ).fetchone()
            if not row or row["expires_at"] <= now or row["attempts"] >= 5:
                raise HTTPException(400, "邮箱验证码已失效，请重新获取")
            if int(row["inviter_user_id"] or 0) != int(inviter["id"]):
                raise HTTPException(400, "邀请码已变更，请重新获取邮箱验证码")
            if not hmac.compare_digest(
                row["code_hash"], self._code_hash("register", email, str(code))
            ):
                db.execute(
                    "UPDATE admin_email_codes SET attempts=attempts+1 WHERE id=?",
                    (row["id"],),
                )
                db.commit()
                raise HTTPException(400, "邮箱验证码不正确")
            try:
                parent_admin_id = (
                    None
                    if inviter["role"] == "super_admin"
                    else int(inviter["parent_admin_id"] or inviter["id"])
                )
                cursor = db.execute(
                    """
                    INSERT INTO admin_users
                        (username, email, password_hash, role, active,
                         parent_admin_id, invited_by_admin_id, created_at, updated_at)
                    VALUES (?, ?, ?, 'admin', 1, ?, ?, ?, ?)
                    """,
                    (
                        username,
                        email,
                        password_hash,
                        parent_admin_id,
                        int(inviter["id"]),
                        now,
                        now,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "账号或邮箱已注册") from exc
            db.execute(
                "UPDATE admin_email_codes SET used_at=? WHERE id=?",
                (now, row["id"]),
            )
            user_id = int(cursor.lastrowid)
            db.execute(
                """
                INSERT INTO admin_auth_audit
                    (created_at, actor_user_id, action, target_user_id, detail)
                VALUES (?, ?, 'user_registered', ?, ?)
                """,
                (
                    now,
                    user_id,
                    user_id,
                    f"default_role=admin,parent_admin_id={parent_admin_id},invited_by={int(inviter['id'])}",
                ),
            )
            user = db.execute(
                "SELECT * FROM admin_users WHERE id=?", (user_id,)
            ).fetchone()
        self._ensure_invitation_codes()
        return self._public_user(user)

    def _create_session(
        self,
        user: dict[str, Any],
        *,
        ip_address: str,
        user_agent: str,
        remember_password: bool,
        family_id: str | None = None,
    ) -> SessionTokens:
        now = _now()
        refresh = secrets.token_urlsafe(48)
        csrf = secrets.token_urlsafe(32)
        family_id = family_id or secrets.token_urlsafe(24)
        with self._connect() as db:
            db.execute(
                """
                INSERT INTO admin_refresh_sessions
                    (user_id, family_id, token_hash, csrf_hash, created_at,
                     expires_at, user_agent, ip_address, persistent)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user["id"],
                    family_id,
                    _token_digest(refresh),
                    _token_digest(csrf),
                    now,
                    now + self.refresh_ttl,
                    str(user_agent or "")[:300],
                    str(ip_address or "")[:80],
                    int(remember_password),
                ),
            )
        return SessionTokens(
            access_token=self._access_for_user(user, now),
            refresh_token=refresh,
            csrf_token=csrf,
            expires_in=self.access_ttl,
            refresh_expires_in=self.refresh_ttl,
            remember_password=remember_password,
            user=user,
        )

    def login(
        self,
        email: str,
        password: str,
        *,
        ip_address: str,
        user_agent: str,
        remember_password: bool = False,
    ) -> SessionTokens:
        email = str(email or "").strip().lower()
        now = _now()
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT * FROM admin_users WHERE email=?", (email,)
            ).fetchone()
            encoded = row["password_hash"] if row else self._dummy_password
            password_ok = _password_verify(str(password or ""), encoded)
            locked = bool(row and int(row["locked_until"] or 0) > now)
            if not row or not password_ok or not row["active"] or locked:
                if row and row["active"]:
                    window_started = int(row["failed_login_window_started"] or 0)
                    if window_started <= now - LOGIN_FAILURE_WINDOW:
                        failed_count = 1
                        window_started = now
                    elif not locked:
                        failed_count = int(row["failed_login_count"] or 0) + 1
                    else:
                        failed_count = int(row["failed_login_count"] or 0)
                    prior_lock = int(row["locked_until"] or 0)
                    locked_until = (
                        now + LOGIN_LOCK_SECONDS
                        if failed_count >= LOGIN_MAX_FAILURES
                        else (prior_lock if prior_lock > now else None)
                    )
                    db.execute(
                        """
                        UPDATE admin_users
                        SET failed_login_count=?, failed_login_window_started=?,
                            locked_until=?, updated_at=?
                        WHERE id=?
                        """,
                        (
                            failed_count,
                            window_started,
                            locked_until,
                            now,
                            row["id"],
                        ),
                    )
                    db.execute(
                        """
                        INSERT INTO admin_auth_audit
                            (created_at, actor_user_id, action, target_user_id,
                             ip_address, detail)
                        VALUES (?, NULL, 'login_failed', ?, ?, ?)
                        """,
                        (
                            now,
                            row["id"],
                            str(ip_address or "")[:80],
                            (
                                "account_locked"
                                if locked or int(locked_until or 0) > now
                                else "invalid_credentials"
                            ),
                        ),
                    )
                    db.commit()
                raise HTTPException(401, "邮箱或密码错误")

            password_hash = (
                _password_rehash_verified_legacy(str(password))
                if _password_needs_rehash(row["password_hash"])
                else row["password_hash"]
            )
            db.execute(
                """
                UPDATE admin_users
                SET password_hash=?, last_login_at=?, last_login_ip=?, updated_at=?,
                    failed_login_count=0, failed_login_window_started=NULL,
                    locked_until=NULL
                WHERE id=?
                """,
                (
                    password_hash,
                    now,
                    str(ip_address or "")[:80],
                    now,
                    row["id"],
                ),
            )
            fresh = db.execute(
                "SELECT * FROM admin_users WHERE id=?", (row["id"],)
            ).fetchone()
            db.execute(
                """
                INSERT INTO admin_auth_audit
                    (created_at, actor_user_id, action, target_user_id, ip_address)
                VALUES (?, ?, 'login_succeeded', ?, ?)
                """,
                (now, row["id"], row["id"], str(ip_address or "")[:80]),
            )
        return self._create_session(
            self._public_user(fresh),
            ip_address=ip_address,
            user_agent=user_agent,
            remember_password=bool(remember_password),
        )

    def refresh(
        self,
        refresh_token: str,
        csrf_token: str,
        *,
        ip_address: str,
        user_agent: str,
    ) -> SessionTokens:
        token_hash = _token_digest(str(refresh_token or ""))
        now = _now()
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT * FROM admin_refresh_sessions WHERE token_hash=?",
                (token_hash,),
            ).fetchone()
            if not row:
                raise HTTPException(401, "刷新凭证无效")
            if row["revoked_at"]:
                db.execute(
                    """
                    UPDATE admin_refresh_sessions SET revoked_at=COALESCE(revoked_at, ?)
                    WHERE user_id=?
                    """,
                    (now, row["user_id"]),
                )
                db.commit()
                raise HTTPException(401, "检测到刷新凭证重复使用，请重新登录")
            if row["expires_at"] <= now:
                db.execute(
                    "UPDATE admin_refresh_sessions SET revoked_at=? WHERE id=?",
                    (now, row["id"]),
                )
                db.commit()
                raise HTTPException(401, "登录已过期，请重新登录")
            if not hmac.compare_digest(
                row["csrf_hash"], _token_digest(str(csrf_token or ""))
            ):
                raise HTTPException(403, "安全校验失败")
            user_row = db.execute(
                "SELECT * FROM admin_users WHERE id=?", (row["user_id"],)
            ).fetchone()
            if not user_row or not user_row["active"]:
                raise HTTPException(401, "账号已停用")
            new_refresh = secrets.token_urlsafe(48)
            new_csrf = secrets.token_urlsafe(32)
            new_hash = _token_digest(new_refresh)
            persistent = bool(row["persistent"])
            db.execute(
                """
                UPDATE admin_refresh_sessions
                SET revoked_at=?, replaced_by_hash=?
                WHERE id=?
                """,
                (now, new_hash, row["id"]),
            )
            db.execute(
                """
                INSERT INTO admin_refresh_sessions
                    (user_id, family_id, token_hash, csrf_hash, created_at,
                     expires_at, user_agent, ip_address, persistent)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["user_id"],
                    row["family_id"],
                    new_hash,
                    _token_digest(new_csrf),
                    now,
                    now + self.refresh_ttl,
                    str(user_agent or "")[:300],
                    str(ip_address or "")[:80],
                    int(persistent),
                ),
            )
            user = self._public_user(user_row)
        return SessionTokens(
            access_token=self._access_for_user(user, now),
            refresh_token=new_refresh,
            csrf_token=new_csrf,
            expires_in=self.access_ttl,
            refresh_expires_in=self.refresh_ttl,
            remember_password=persistent,
            user=user,
        )

    def logout(self, refresh_token: str) -> None:
        if not refresh_token:
            return
        with self._connect() as db:
            db.execute(
                """
                UPDATE admin_refresh_sessions SET revoked_at=COALESCE(revoked_at, ?)
                WHERE token_hash=?
                """,
                (_now(), _token_digest(refresh_token)),
            )

    def list_users(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                """
                SELECT u.*,
                       parent.username AS parent_admin_name,
                       inviter.username AS invited_by_admin_name,
                       invitation.code_ciphertext AS invitation_code_ciphertext,
                       CASE WHEN c.user_id IS NULL THEN 0 ELSE 1 END
                           AS authorization_code_configured,
                       COALESCE(c.enabled, 0) AS authorization_code_enabled,
                       c.updated_at AS authorization_code_updated_at,
                       c.code_ciphertext AS authorization_code_ciphertext,
                       presence.active_until AS presence_active_until
                FROM admin_users u
                LEFT JOIN admin_users parent ON parent.id=u.parent_admin_id
                LEFT JOIN admin_users inviter ON inviter.id=u.invited_by_admin_id
                LEFT JOIN admin_invitation_codes invitation ON invitation.user_id=u.id
                LEFT JOIN admin_client_codes c ON c.user_id=u.id
                LEFT JOIN (
                    SELECT user_id,
                           MAX(active_until) AS active_until
                    FROM admin_web_presence
                    GROUP BY user_id
                ) presence ON presence.user_id=u.id
                ORDER BY u.created_at DESC, u.id DESC
                """
            ).fetchall()
        users = [self._public_user(row) for row in rows]
        if self._runtime_state is not None:
            presence = self._runtime_state.list_presence()
            now = _now()
            for user in users:
                runtime = presence.get(int(user["id"]))
                if not runtime:
                    continue
                user["last_online_at"] = max(
                    int(user.get("last_online_at") or 0),
                    int(runtime["last_seen_at"] or 0),
                )
                user["online"] = int(runtime["active_until"] or 0) > now
        return users

    def update_web_presence(
        self,
        actor: dict[str, Any],
        client_id: str,
        active: bool,
    ) -> dict[str, Any]:
        """记录真实管理网页的前台在线租约。

        后台任务、WebSocket 连接和隐藏标签页都不会调用 active=True；租约用于
        覆盖浏览器崩溃或断网时来不及发送离线通知的情况。
        """
        client_id = str(client_id or "").strip()
        if not WEB_PRESENCE_CLIENT_RE.fullmatch(client_id):
            raise HTTPException(400, "在线会话标识无效")
        if not isinstance(active, bool):
            raise HTTPException(400, "active 必须为布尔值")
        now = _now()
        active_until = now + WEB_PRESENCE_LEASE_SECONDS if active else 0
        if self._runtime_state is not None:
            self._runtime_state.update_presence(
                int(actor["id"]),
                client_id,
                now,
                active_until,
                retention_seconds=WEB_PRESENCE_RETENTION_SECONDS,
            )
        else:
            with self._connect() as db:
                db.execute(
                    """
                    INSERT INTO admin_web_presence
                        (user_id, client_id, last_seen_at, active_until)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(user_id, client_id) DO UPDATE SET
                        last_seen_at=excluded.last_seen_at,
                        active_until=excluded.active_until
                    """,
                    (int(actor["id"]), client_id, now, active_until),
                )
                db.execute(
                    "UPDATE admin_users SET last_online_at=? WHERE id=?",
                    (now, int(actor["id"])),
                )
                db.execute(
                    """
                    DELETE FROM admin_web_presence
                    WHERE active_until < ? AND last_seen_at < ?
                    """,
                    (now, now - WEB_PRESENCE_RETENTION_SECONDS),
                )
        return {
            "online": active,
            "last_online_at": now,
            "lease_seconds": WEB_PRESENCE_LEASE_SECONDS,
        }

    def owner_directory_for(self, actor: dict[str, Any]) -> list[dict[str, Any]]:
        """返回当前身份可见的代理目录，不向非超管泄露邮箱和授权码。"""
        visible_ids = self.visible_owner_ids(actor)
        users = self.list_users()
        if visible_ids is not None:
            users = [user for user in users if int(user["id"]) in visible_ids]
        return [
            {
                "id": user["id"],
                "username": user["username"],
                "role": user["role"],
                "agent_level": user["agent_level"],
                "parent_admin_id": user["parent_admin_id"],
                "parent_admin_name": user.get("parent_admin_name"),
                "active": user["active"],
            }
            for user in users
        ]

    def management_users_for(self, actor: dict[str, Any]) -> list[dict[str, Any]]:
        """返回管理系统只读视图可见的完整账号信息。

        超级管理员可见全部；一级代理可见本人和直属二级代理；二级代理只
        可见本人。写接口仍单独要求超级管理员，不能因为获得只读详情而扩大
        修改权限。
        """
        visible_ids = self.visible_owner_ids(actor)
        users = self.list_users()
        if visible_ids is None:
            return users
        return [user for user in users if int(user["id"]) in visible_ids]

    def owner_choices(self) -> list[dict[str, Any]]:
        """返回可承接客户数据的管理员，用于超级管理员调整归属。"""
        return [
            {
                "id": user["id"],
                "username": user["username"],
                "role": user["role"],
                "agent_level": user["agent_level"],
                "parent_admin_id": user["parent_admin_id"],
                "active": user["active"],
            }
            for user in self.list_users()
        ]

    def default_owner_id(self) -> int:
        """历史数据统一归给最早创建的超级管理员。"""
        with self._connect() as db:
            row = db.execute(
                """
                SELECT id FROM admin_users
                WHERE role='super_admin'
                ORDER BY created_at, id LIMIT 1
                """
            ).fetchone()
        if not row:
            raise HTTPException(503, "系统尚未配置超级管理员")
        return int(row["id"])

    def owner_name(self, user_id: int) -> str:
        with self._connect() as db:
            row = db.execute(
                "SELECT username FROM admin_users WHERE id=?", (int(user_id),)
            ).fetchone()
        return str(row["username"]) if row else "已删除管理员"

    def owner_names(self, user_ids) -> dict[int, str]:
        """批量解析管理员名称；一个列表快照只打开一次 SQLite 连接。"""
        normalized_ids = sorted({int(user_id) for user_id in user_ids})
        if not normalized_ids:
            return {}
        placeholders = ",".join("?" for _ in normalized_ids)
        with self._connect() as db:
            rows = db.execute(
                f"SELECT id, username FROM admin_users WHERE id IN ({placeholders})",
                normalized_ids,
            ).fetchall()
        names = {int(row["id"]): str(row["username"]) for row in rows}
        return {
            user_id: names.get(user_id, "已删除管理员")
            for user_id in normalized_ids
        }

    def ensure_owner(self, user_id: int) -> dict[str, Any]:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM admin_users WHERE id=?", (int(user_id),)
            ).fetchone()
        if not row:
            raise HTTPException(404, "目标代理不存在")
        return self._public_user(row)

    @staticmethod
    def normalize_push_config(config: dict | None) -> dict[str, Any]:
        """校验并复制管理员自己的推送配置，避免保存不可执行或危险的动作。"""
        if not isinstance(config, dict):
            raise HTTPException(400, "推送配置格式不正确")
        actions = config.get("push_actions", [])
        if not isinstance(actions, list):
            raise HTTPException(400, "push_actions 必须是数组")
        normalized_actions: list[str] = []
        for raw_action in actions:
            action = str(raw_action or "").strip()
            if action not in PUSH_ACTIONS:
                raise HTTPException(400, f"不支持的推送渠道：{action or '空'}")
            if action not in normalized_actions:
                normalized_actions.append(action)
        normalized: dict[str, Any] = {"push_actions": normalized_actions}
        for action in normalized_actions:
            value = config.get(action)
            if not isinstance(value, dict):
                raise HTTPException(400, f"{action} 推送参数格式不正确")
            normalized[action] = json.loads(json.dumps(value, ensure_ascii=False))
        if len(json.dumps(normalized, ensure_ascii=False)) > 32_768:
            raise HTTPException(400, "推送配置过大")
        return normalized

    def load_push_config(self, user_id: int) -> dict[str, Any] | None:
        """读取指定管理员配置；不存在返回 None，供超级管理员旧配置迁移使用。"""
        with self._connect() as db:
            row = db.execute(
                "SELECT push_config FROM admin_push_settings WHERE user_id=?",
                (int(user_id),),
            ).fetchone()
        if not row:
            return None
        try:
            return self.normalize_push_config(json.loads(row["push_config"]))
        except (json.JSONDecodeError, HTTPException):
            log.warning("管理员推送配置损坏，已按空配置处理: user_id=%s", user_id)
            return {"push_actions": []}

    def save_push_config(self, user_id: int, config: dict | None) -> dict[str, Any]:
        """保存当前管理员自己的推送配置。"""
        normalized = self.normalize_push_config(config)
        now = _now()
        with self._lock, self._connect() as db:
            user = db.execute(
                "SELECT id, active FROM admin_users WHERE id=?", (int(user_id),)
            ).fetchone()
            if not user or not user["active"]:
                raise HTTPException(404, "代理不存在或已停用")
            db.execute(
                """
                INSERT INTO admin_push_settings(user_id, push_config, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    push_config=excluded.push_config,
                    updated_at=excluded.updated_at
                """,
                (
                    int(user_id),
                    json.dumps(normalized, ensure_ascii=False, separators=(",", ":")),
                    now,
                ),
            )
        return {"push_config": normalized, "updated_at": now}

    def _client_code_hash(self, code: str) -> str:
        return hmac.new(
            self.secret,
            f"client-authorization|{code}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _public_auth_client_hash(self, client_id: str) -> str:
        return hmac.new(
            self.secret,
            f"public-authorization-client|{client_id}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _public_auth_binding_hash(self, binding: str) -> str:
        return hmac.new(
            self.secret,
            f"public-authorization-binding|{binding}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _check_public_auth_throttle(self, client_id: str, now: int) -> None:
        if not client_id:
            return
        client_hash = self._public_auth_client_hash(client_id)
        if self._runtime_state is not None:
            if now >= self._public_auth_cleanup_at:
                self._runtime_state.cleanup_failures(
                    now - max(PUBLIC_AUTH_FAILURE_WINDOW, PUBLIC_AUTH_LOCK_SECONDS) * 2
                )
                self._public_auth_cleanup_at = now + 60
            row = self._runtime_state.get_failure(client_hash)
            if not row:
                return
            if int(row.get("locked_until") or 0) > now:
                raise HTTPException(
                    429,
                    "请求过于频繁，请稍后重试",
                    headers={"Retry-After": str(int(row["locked_until"]) - now)},
                )
            if int(row["window_started"]) + PUBLIC_AUTH_FAILURE_WINDOW <= now:
                self._runtime_state.delete_failure(client_hash)
            return
        with self._lock, self._connect() as db:
            if now >= self._public_auth_cleanup_at:
                db.execute(
                    "DELETE FROM public_authorization_failures WHERE updated_at < ?",
                    (now - max(PUBLIC_AUTH_FAILURE_WINDOW, PUBLIC_AUTH_LOCK_SECONDS) * 2,),
                )
                self._public_auth_cleanup_at = now + 60
            row = db.execute(
                "SELECT * FROM public_authorization_failures WHERE client_hash=?",
                (client_hash,),
            ).fetchone()
            if not row:
                return
            if int(row["locked_until"] or 0) > now:
                raise HTTPException(
                    429,
                    "请求过于频繁，请稍后重试",
                    headers={"Retry-After": str(int(row["locked_until"]) - now)},
                )
            if int(row["window_started"]) + PUBLIC_AUTH_FAILURE_WINDOW <= now:
                db.execute(
                    "DELETE FROM public_authorization_failures WHERE client_hash=?",
                    (client_hash,),
                )

    def _record_public_auth_failure(self, client_id: str, now: int) -> None:
        if not client_id:
            return
        client_hash = self._public_auth_client_hash(client_id)
        if self._runtime_state is not None:
            row = self._runtime_state.record_failure(
                client_hash,
                now=now,
                window_seconds=PUBLIC_AUTH_FAILURE_WINDOW,
                failure_limit=PUBLIC_AUTH_FAILURE_LIMIT,
                lock_seconds=PUBLIC_AUTH_LOCK_SECONDS,
            )
            failed_count = int(row["failed_count"])
            locked_until = row.get("locked_until")
            log.warning(
                "用户端授权失败: client=%s failures=%s locked=%s",
                client_hash[:12], failed_count, bool(locked_until),
            )
            return
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT * FROM public_authorization_failures WHERE client_hash=?",
                (client_hash,),
            ).fetchone()
            if not row or int(row["window_started"]) + PUBLIC_AUTH_FAILURE_WINDOW <= now:
                failed_count = 1
                window_started = now
            else:
                failed_count = int(row["failed_count"]) + 1
                window_started = int(row["window_started"])
            locked_until = (
                now + PUBLIC_AUTH_LOCK_SECONDS
                if failed_count >= PUBLIC_AUTH_FAILURE_LIMIT
                else None
            )
            db.execute(
                """
                INSERT INTO public_authorization_failures
                    (client_hash, failed_count, window_started, locked_until, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(client_hash) DO UPDATE SET
                    failed_count=excluded.failed_count,
                    window_started=excluded.window_started,
                    locked_until=excluded.locked_until,
                    updated_at=excluded.updated_at
                """,
                (client_hash, failed_count, window_started, locked_until, now),
            )
        log.warning(
            "用户端授权失败: client=%s failures=%s locked=%s",
            client_hash[:12],
            failed_count,
            bool(locked_until),
        )

    def _clear_public_auth_failures(self, client_id: str) -> None:
        if not client_id:
            return
        client_hash = self._public_auth_client_hash(client_id)
        if self._runtime_state is not None:
            self._runtime_state.delete_failure(client_hash)
            return
        with self._lock, self._connect() as db:
            exists = db.execute(
                "SELECT 1 FROM public_authorization_failures WHERE client_hash=?",
                (client_hash,),
            ).fetchone()
            if not exists:
                return
            db.execute(
                "DELETE FROM public_authorization_failures WHERE client_hash=?",
                (client_hash,),
            )

    def _client_code_key(self) -> bytes:
        return hmac.new(
            self.secret,
            b"client-authorization-encryption-v1",
            hashlib.sha256,
        ).digest()

    def _invitation_code_hash(self, code: str) -> str:
        return hmac.new(
            self.secret,
            f"admin-invitation|{str(code or '').upper()}".encode("ascii"),
            hashlib.sha256,
        ).hexdigest()

    def _encrypt_invitation_code(self, user_id: int, code: str) -> str:
        nonce = secrets.token_bytes(12)
        cipher = AES.new(self._client_code_key(), AES.MODE_GCM, nonce=nonce)
        cipher.update(f"admin-invitation-code|{int(user_id)}".encode("ascii"))
        ciphertext, tag = cipher.encrypt_and_digest(code.encode("ascii"))
        return ".".join(("v1", _b64url(nonce), _b64url(ciphertext), _b64url(tag)))

    def _decrypt_invitation_code(self, user_id: int, encoded: str) -> str | None:
        try:
            version, nonce, ciphertext, tag = str(encoded).split(".")
            if version != "v1":
                raise ValueError("unsupported version")
            cipher = AES.new(
                self._client_code_key(),
                AES.MODE_GCM,
                nonce=_b64url_decode(nonce),
            )
            cipher.update(f"admin-invitation-code|{int(user_id)}".encode("ascii"))
            code = cipher.decrypt_and_verify(
                _b64url_decode(ciphertext), _b64url_decode(tag)
            ).decode("ascii")
            if not INVITATION_CODE_RE.fullmatch(code):
                raise ValueError("invalid invitation code")
            return code
        except (ValueError, UnicodeDecodeError, binascii.Error):
            log.warning("管理员邀请码密文无法解密: user_id=%s", user_id)
            return None

    def _ensure_invitation_codes(self) -> None:
        """为既有与新建管理账号补齐不可预测且全局唯一的邀请码。"""
        now = _now()
        with self._lock, self._connect() as db:
            users = db.execute(
                """
                SELECT u.id, c.code_ciphertext FROM admin_users u
                LEFT JOIN admin_invitation_codes c ON c.user_id=u.id
                """
            ).fetchall()
            for row in users:
                user_id = int(row["id"])
                if row["code_ciphertext"] and self._decrypt_invitation_code(
                    user_id, row["code_ciphertext"]
                ):
                    continue
                for _ in range(64):
                    code = self._generate_invitation_code()
                    try:
                        db.execute(
                            """
                            INSERT INTO admin_invitation_codes
                                (user_id, code_hash, code_ciphertext, created_at)
                            VALUES (?, ?, ?, ?)
                            ON CONFLICT(user_id) DO UPDATE SET
                                code_hash=excluded.code_hash,
                                code_ciphertext=excluded.code_ciphertext,
                                created_at=excluded.created_at
                            """,
                            (
                                user_id,
                                self._invitation_code_hash(code),
                                self._encrypt_invitation_code(user_id, code),
                                now,
                            ),
                        )
                        break
                    except sqlite3.IntegrityError:
                        continue
                else:
                    raise RuntimeError("无法生成唯一管理员邀请码")

    @staticmethod
    def _generate_invitation_code() -> str:
        """固定六位并保证字母、数字两种字符都实际出现。"""
        chars = [
            secrets.choice(INVITATION_LETTERS),
            secrets.choice(INVITATION_DIGITS),
            *(secrets.choice(INVITATION_ALPHABET) for _ in range(4)),
        ]
        secrets.SystemRandom().shuffle(chars)
        return "".join(chars)

    def invitation_code_for(self, actor: dict[str, Any]) -> dict[str, Any]:
        with self._connect() as db:
            row = db.execute(
                "SELECT code_ciphertext FROM admin_invitation_codes WHERE user_id=?",
                (int(actor["id"]),),
            ).fetchone()
        code = self._decrypt_invitation_code(int(actor["id"]), row["code_ciphertext"]) if row else None
        if not code:
            raise HTTPException(503, "邀请码暂时无法读取")
        return {"invitation_code": code}

    def _inviter_for_code(self, code: str) -> sqlite3.Row | None:
        normalized = str(code or "").strip().upper()
        if not INVITATION_CODE_RE.fullmatch(normalized):
            return None
        with self._connect() as db:
            return db.execute(
                """
                SELECT u.id, u.username, u.role, u.active, u.parent_admin_id
                FROM admin_invitation_codes c
                JOIN admin_users u ON u.id=c.user_id
                WHERE c.code_hash=?
                """,
                (self._invitation_code_hash(normalized),),
            ).fetchone()

    def _encrypt_client_code(self, user_id: int, code: str) -> str:
        nonce = secrets.token_bytes(12)
        cipher = AES.new(self._client_code_key(), AES.MODE_GCM, nonce=nonce)
        cipher.update(f"admin-client-code|{int(user_id)}".encode("ascii"))
        ciphertext, tag = cipher.encrypt_and_digest(code.encode("utf-8"))
        return ".".join(
            ("v1", _b64url(nonce), _b64url(ciphertext), _b64url(tag))
        )

    def _decrypt_client_code(self, user_id: int, encoded: str) -> str | None:
        try:
            version, nonce, ciphertext, tag = str(encoded).split(".")
            if version != "v1":
                raise ValueError("unsupported version")
            cipher = AES.new(
                self._client_code_key(),
                AES.MODE_GCM,
                nonce=_b64url_decode(nonce),
            )
            cipher.update(f"admin-client-code|{int(user_id)}".encode("ascii"))
            plaintext = cipher.decrypt_and_verify(
                _b64url_decode(ciphertext),
                _b64url_decode(tag),
            ).decode("utf-8")
            if not CLIENT_CODE_RE.fullmatch(plaintext):
                raise ValueError("invalid client code")
            return plaintext
        except (ValueError, UnicodeDecodeError, binascii.Error):
            log.warning("管理员授权码密文无法解密: user_id=%s", user_id)
            return None

    def set_client_code(
        self,
        actor: dict[str, Any],
        target_id: int,
        code: str,
        *,
        ip_address: str,
    ) -> dict[str, Any]:
        if actor.get("role") != "super_admin":
            raise HTTPException(403, "仅超级管理员可以设置授权码")
        code = str(code or "").strip()
        if not CLIENT_CODE_RE.fullmatch(code):
            raise HTTPException(400, "授权码需为 6–32 位字母、数字、短横线或下划线")
        now = _now()
        digest = self._client_code_hash(code)
        ciphertext = self._encrypt_client_code(int(target_id), code)
        with self._lock, self._connect() as db:
            target = db.execute(
                "SELECT id, username FROM admin_users WHERE id=?", (int(target_id),)
            ).fetchone()
            if not target:
                raise HTTPException(404, "代理不存在")
            duplicate = db.execute(
                "SELECT user_id FROM admin_client_codes WHERE code_hash=? AND user_id<>?",
                (digest, int(target_id)),
            ).fetchone()
            if duplicate:
                raise HTTPException(409, "该授权码已分配给其他代理")
            db.execute(
                """
                INSERT INTO admin_client_codes
                    (user_id, code_hash, code_ciphertext, enabled, version,
                     updated_at, updated_by)
                VALUES (?, ?, ?, 1, 1, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    code_hash=excluded.code_hash,
                    code_ciphertext=excluded.code_ciphertext,
                    enabled=1,
                    version=admin_client_codes.version+1,
                    updated_at=excluded.updated_at,
                    updated_by=excluded.updated_by
                """,
                (int(target_id), digest, ciphertext, now, int(actor["id"])),
            )
            db.execute(
                """
                INSERT INTO admin_auth_audit
                    (created_at, actor_user_id, action, target_user_id, ip_address, detail)
                VALUES (?, ?, 'client_code_updated', ?, ?, 'enabled=1')
                """,
                (now, int(actor["id"]), int(target_id), str(ip_address or "")[:80]),
            )
        return {"configured": True, "enabled": True, "updated_at": now}

    def set_client_code_enabled(
        self,
        actor: dict[str, Any],
        target_id: int,
        enabled: bool,
        *,
        ip_address: str,
    ) -> dict[str, Any]:
        if actor.get("role") != "super_admin":
            raise HTTPException(403, "仅超级管理员可以启用或禁用授权码")
        now = _now()
        with self._lock, self._connect() as db:
            row = db.execute(
                "SELECT user_id FROM admin_client_codes WHERE user_id=?",
                (int(target_id),),
            ).fetchone()
            if not row:
                raise HTTPException(404, "该代理尚未设置授权码")
            db.execute(
                """
                UPDATE admin_client_codes
                SET enabled=?, version=version+1, updated_at=?, updated_by=?
                WHERE user_id=?
                """,
                (int(enabled), now, int(actor["id"]), int(target_id)),
            )
            db.execute(
                """
                INSERT INTO admin_auth_audit
                    (created_at, actor_user_id, action, target_user_id, ip_address, detail)
                VALUES (?, ?, 'client_code_toggled', ?, ?, ?)
                """,
                (
                    now,
                    int(actor["id"]),
                    int(target_id),
                    str(ip_address or "")[:80],
                    f"enabled={int(enabled)}",
                ),
            )
        return {"configured": True, "enabled": bool(enabled), "updated_at": now}

    def issue_client_grant(
        self,
        code: str,
        *,
        client_id: str = "",
        binding: str = "",
    ) -> dict[str, Any]:
        code = str(code or "").strip()
        now = _now()
        self._check_public_auth_throttle(client_id, now)
        # 统一失败文案，避免枚举授权码或管理员状态。
        if not CLIENT_CODE_RE.fullmatch(code):
            self._record_public_auth_failure(client_id, now)
            raise HTTPException(401, "授权码错误或已停用")
        with self._connect() as db:
            row = db.execute(
                """
                SELECT u.id, u.username, u.active, c.enabled, c.version
                FROM admin_client_codes c
                JOIN admin_users u ON u.id=c.user_id
                WHERE c.code_hash=?
                """,
                (self._client_code_hash(code),),
            ).fetchone()
        if not row or not row["active"] or not row["enabled"]:
            self._record_public_auth_failure(client_id, now)
            raise HTTPException(401, "授权码错误或已停用")
        self._clear_public_auth_failures(client_id)
        expires_in = PUBLIC_AUTH_GRANT_TTL
        payload = {
            "iss": "ticket-dispatcher",
            "aud": "ticket-dispatcher-public",
            "typ": "authorization_grant",
            "sub": str(row["id"]),
            "ver": int(row["version"]),
            "iat": now,
            "exp": now + expires_in,
            "jti": secrets.token_urlsafe(12),
        }
        if binding:
            payload["cnf"] = self._public_auth_binding_hash(binding)
        token = self._jwt(payload)
        return {
            "authorization_token": token,
            "expires_in": expires_in,
            "administrator": {"id": int(row["id"]), "username": row["username"]},
        }

    def verify_client_grant(
        self,
        token: str,
        *,
        binding: str = "",
    ) -> dict[str, Any]:
        try:
            encoded_header, encoded_payload, encoded_signature = str(token or "").split(".")
            signing_input = f"{encoded_header}.{encoded_payload}"
            expected = hmac.new(
                self.secret, signing_input.encode("ascii"), hashlib.sha256
            ).digest()
            supplied = _b64url_decode(encoded_signature)
            if len(supplied) != len(expected) or not hmac.compare_digest(expected, supplied):
                raise ValueError
            header = json.loads(_b64url_decode(encoded_header))
            payload = json.loads(_b64url_decode(encoded_payload))
            now = _now()
            if (
                header != {"alg": "HS256", "typ": "JWT"}
                or payload.get("iss") != "ticket-dispatcher"
                or payload.get("aud") != "ticket-dispatcher-public"
                or payload.get("typ") != "authorization_grant"
                or not str(payload.get("sub") or "").isdigit()
                or not isinstance(payload.get("ver"), int)
                or not isinstance(payload.get("iat"), int)
                or not isinstance(payload.get("exp"), int)
                or payload["iat"] > now + 60
                or payload["exp"] <= now
                or payload["exp"] <= payload["iat"]
                or not isinstance(payload.get("jti"), str)
                or not 8 <= len(payload["jti"]) <= 128
            ):
                raise ValueError
            token_binding = payload.get("cnf")
            if token_binding is not None:
                expected_binding = self._public_auth_binding_hash(binding) if binding else ""
                if (
                    not isinstance(token_binding, str)
                    or not expected_binding
                    or not hmac.compare_digest(token_binding, expected_binding)
                ):
                    raise ValueError
            elif binding:
                # 带客户端绑定上下文的生产请求不接受部署前签发的未绑定令牌。
                raise ValueError
        except (ValueError, TypeError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError):
            raise HTTPException(401, "授权已失效，请重新输入授权码")
        with self._connect() as db:
            row = db.execute(
                """
                SELECT u.id, u.username, u.active, c.enabled, c.version
                FROM admin_users u
                JOIN admin_client_codes c ON c.user_id=u.id
                WHERE u.id=?
                """,
                (int(payload["sub"]),),
            ).fetchone()
        if (
            not row
            or not row["active"]
            or not row["enabled"]
            or int(row["version"]) != payload["ver"]
        ):
            raise HTTPException(401, "授权已失效，请重新输入授权码")
        return {
            "id": int(row["id"]),
            "username": row["username"],
            "grant_id": payload["jti"],
        }

    def update_user(
        self,
        actor: dict[str, Any],
        target_id: int,
        *,
        role: str | None,
        active: bool | None,
        parent_admin_id: int | None | object = ...,
        ip_address: str,
    ) -> dict[str, Any]:
        if actor.get("role") != "super_admin":
            raise HTTPException(403, "仅超级管理员可以执行此操作")
        if role is not None and role not in ROLES:
            raise HTTPException(400, "角色无效")
        if int(actor["id"]) == int(target_id):
            raise HTTPException(400, "不能修改当前登录账号")
        now = _now()
        with self._lock, self._connect() as db:
            target = db.execute(
                "SELECT * FROM admin_users WHERE id=?", (target_id,)
            ).fetchone()
            if not target:
                raise HTTPException(404, "代理不存在")
            next_role = role or target["role"]
            next_active = int(active if active is not None else bool(target["active"]))
            next_parent_id = (
                target["parent_admin_id"]
                if parent_admin_id is ...
                else parent_admin_id
            )
            next_parent_id = (
                int(next_parent_id) if next_parent_id is not None else None
            )
            children = int(db.execute(
                "SELECT COUNT(*) AS total FROM admin_users WHERE parent_admin_id=?",
                (int(target_id),),
            ).fetchone()["total"])
            if target["role"] == "super_admin" and (
                next_role != "super_admin" or not next_active
            ):
                count = db.execute(
                    """
                    SELECT COUNT(*) AS total FROM admin_users
                    WHERE role='super_admin' AND active=1
                    """
                ).fetchone()["total"]
                if count <= 1:
                    raise HTTPException(409, "系统必须保留至少一个启用的超级管理员")
            if next_role == "super_admin":
                next_parent_id = None
            elif next_parent_id is not None:
                if int(target_id) == next_parent_id:
                    raise HTTPException(400, "二级代理不能隶属于自己")
                parent = db.execute(
                    "SELECT id, role, active, parent_admin_id FROM admin_users WHERE id=?",
                    (next_parent_id,),
                ).fetchone()
                if (
                    not parent
                    or parent["role"] != "admin"
                    or parent["parent_admin_id"] is not None
                ):
                    raise HTTPException(400, "二级代理必须隶属于一级代理")
                if not parent["active"]:
                    raise HTTPException(409, "直属一级代理已停用")
                if children:
                    raise HTTPException(409, "该一级代理仍有二级代理，请先调整下级归属")
            if children and (next_role != "admin" or not next_active):
                raise HTTPException(409, "该一级代理仍有二级代理，请先调整下级归属")
            db.execute(
                """
                UPDATE admin_users
                SET role=?, active=?, parent_admin_id=?, updated_at=?,
                    token_version=token_version+1
                WHERE id=?
                """,
                (next_role, next_active, next_parent_id, now, target_id),
            )
            db.execute(
                """
                UPDATE admin_refresh_sessions SET revoked_at=COALESCE(revoked_at, ?)
                WHERE user_id=?
                """,
                (now, target_id),
            )
            db.execute(
                """
                INSERT INTO admin_auth_audit
                    (created_at, actor_user_id, action, target_user_id, ip_address, detail)
                VALUES (?, ?, 'user_updated', ?, ?, ?)
                """,
                (
                    now,
                    actor["id"],
                    target_id,
                    str(ip_address or "")[:80],
                    f"role={next_role},active={next_active},parent_admin_id={next_parent_id}",
                ),
            )
            updated = db.execute(
                "SELECT * FROM admin_users WHERE id=?", (target_id,)
            ).fetchone()
        return self._public_user(updated)

    def delete_user(
        self,
        actor: dict[str, Any],
        target_id: int,
        *,
        ip_address: str,
    ) -> None:
        if actor.get("role") != "super_admin":
            raise HTTPException(403, "仅超级管理员可以执行此操作")
        if int(actor["id"]) == int(target_id):
            raise HTTPException(400, "不能删除当前登录账号")
        now = _now()
        with self._lock, self._connect() as db:
            target = db.execute(
                "SELECT * FROM admin_users WHERE id=?", (target_id,)
            ).fetchone()
            if not target:
                raise HTTPException(404, "代理不存在")
            if target["role"] == "super_admin":
                count = db.execute(
                    "SELECT COUNT(*) AS total FROM admin_users WHERE role='super_admin'"
                ).fetchone()["total"]
                if count <= 1:
                    raise HTTPException(409, "系统必须保留至少一个超级管理员")
            if db.execute(
                "SELECT 1 FROM admin_users WHERE parent_admin_id=? LIMIT 1",
                (int(target_id),),
            ).fetchone():
                raise HTTPException(409, "该一级代理仍有二级代理，请先调整下级归属")
            db.execute(
                """
                INSERT INTO admin_auth_audit
                    (created_at, actor_user_id, action, target_user_id, ip_address, detail)
                VALUES (?, ?, 'user_deleted', ?, ?, ?)
                """,
                (
                    now,
                    actor["id"],
                    target_id,
                    str(ip_address or "")[:80],
                    f"username={target['username']},role={target['role']}",
                ),
            )
            db.execute(
                "DELETE FROM admin_email_codes WHERE email=?", (target["email"],)
            )
            db.execute("DELETE FROM admin_users WHERE id=?", (target_id,))

    def issue_ws_ticket(
        self,
        user_id: int,
        token_version: int,
        perspective: str = "",
    ) -> str:
        ticket = secrets.token_urlsafe(32)
        now = _now()
        with self._lock:
            self._ws_tickets = {
                key: value for key, value in self._ws_tickets.items()
                if value[2] > now
            }
            self._ws_tickets[_token_digest(ticket)] = (
                int(user_id),
                int(token_version),
                now + 30,
                LEVEL_ONE_PERSPECTIVE
                if perspective == LEVEL_ONE_PERSPECTIVE
                else "",
            )
        return ticket

    def consume_ws_ticket(self, ticket: str) -> dict[str, Any]:
        now = _now()
        with self._lock:
            value = self._ws_tickets.pop(_token_digest(str(ticket or "")), None)
        if not value or value[2] <= now:
            raise HTTPException(401, "WebSocket 凭证无效")
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM admin_users WHERE id=?", (value[0],)
            ).fetchone()
        if (
            not row
            or not row["active"]
            or int(row["token_version"]) != value[1]
        ):
            raise HTTPException(401, "账号已停用")
        user = self.with_visibility_scope(self._public_user(row))
        return self.apply_perspective(user, value[3])


def _client_ip(request: Request) -> str:
    direct = request.client.host if request.client else ""
    if direct in {"127.0.0.1", "::1"}:
        return str(request.headers.get("x-real-ip") or direct)
    return str(direct)


def _session_cookie_names(secure: bool) -> tuple[str, str]:
    if secure:
        return REFRESH_COOKIE, CSRF_COOKIE
    return LEGACY_REFRESH_COOKIE, LEGACY_CSRF_COOKIE


def _session_response(
    response: Response,
    tokens: SessionTokens,
    secure: bool,
    *,
    ws_ticket: str = "",
) -> dict:
    refresh_cookie, csrf_cookie = _session_cookie_names(secure)
    cookie_options = {
        "httponly": True,
        "secure": secure,
        "samesite": "strict",
        "path": "/",
    }
    if tokens.remember_password:
        cookie_options["max_age"] = tokens.refresh_expires_in
    response.set_cookie(refresh_cookie, tokens.refresh_token, **cookie_options)

    csrf_options = {
        **cookie_options,
        "httponly": False,
    }
    response.set_cookie(csrf_cookie, tokens.csrf_token, **csrf_options)
    response.headers["Cache-Control"] = "no-store"
    payload = {
        "access_token": tokens.access_token,
        "token_type": "bearer",
        "expires_in": tokens.expires_in,
        "user": tokens.user,
    }
    if ws_ticket:
        payload["ws_ticket"] = ws_ticket
    return payload


def _clear_session_cookies(response: Response, secure: bool) -> None:
    # 同时清理旧名称，确保升级后不会遗留可用的旧会话 Cookie。
    for refresh_cookie, csrf_cookie, cookie_secure in {
        (*_session_cookie_names(secure), secure),
        (LEGACY_REFRESH_COOKIE, LEGACY_CSRF_COOKIE, False),
    }:
        response.delete_cookie(
            refresh_cookie,
            path="/",
            httponly=True,
            secure=cookie_secure,
            samesite="strict",
        )
        response.delete_cookie(
            csrf_cookie,
            path="/",
            httponly=False,
            secure=cookie_secure,
            samesite="strict",
        )


def create_auth_router(service: AdminAuthService) -> APIRouter:
    router = APIRouter(prefix="/auth", tags=["admin-auth"])

    @router.get("/geetest/config")
    def geetest_config(scene: str = "register"):
        return service.geetest_config(scene)

    @router.get("/geetest/bootstrap.js")
    def geetest_bootstrap():
        global _geetest4_script_cache
        if not _geetest4_script_cache:
            with _geetest4_script_lock:
                if not _geetest4_script_cache:
                    try:
                        import httpx

                        response = httpx.get(
                            GEETEST4_SCRIPT_URL,
                            timeout=10,
                            headers={"User-Agent": "Mozilla/5.0"},
                        )
                        response.raise_for_status()
                        script = response.text
                    except Exception as exc:  # noqa: BLE001
                        raise HTTPException(502, "极验组件暂时不可用") from exc
                    if (
                        "initGeetest4" not in script
                        or len(script.encode("utf-8")) > 512 * 1024
                    ):
                        raise HTTPException(502, "极验组件内容校验失败")
                    _geetest4_script_cache = script
        return Response(
            content=_geetest4_script_cache,
            media_type="application/javascript",
            headers={
                "Cache-Control": "public, max-age=3600",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.post("/register/email-code")
    def registration_code(body: dict):
        return service.request_registration_code(
            str(body.get("username") or ""),
            str(body.get("email") or ""),
            body.get("geetest") or {},
            str(body.get("invitation_code") or ""),
        )

    @router.post("/register")
    def register(body: dict):
        user = service.register(
            str(body.get("username") or ""),
            str(body.get("email") or ""),
            str(body.get("password") or ""),
            str(body.get("code") or ""),
            str(body.get("invitation_code") or ""),
        )
        return {"status": "created", "user": user}

    @router.post("/password-reset/email-code")
    def password_reset_code(body: dict):
        return service.request_password_reset_code(
            str(body.get("email") or ""),
            body.get("geetest") or {},
        )

    @router.post("/password-reset")
    def password_reset(body: dict):
        service.reset_password(
            str(body.get("email") or ""),
            str(body.get("code") or ""),
            str(body.get("password") or ""),
        )
        return {"status": "updated"}

    @router.post("/login")
    def login(body: dict, request: Request, response: Response):
        service._verify_geetest("login", body.get("geetest") or {})
        tokens = service.login(
            str(body.get("email") or ""),
            str(body.get("password") or ""),
            ip_address=_client_ip(request),
            user_agent=request.headers.get("user-agent", ""),
            remember_password=body.get("remember_password") is True,
        )
        return _session_response(
            response,
            tokens,
            service.cookie_secure,
            ws_ticket=service.issue_ws_ticket(
                tokens.user["id"], tokens.user["token_version"]
            ),
        )

    @router.post("/refresh")
    def refresh(request: Request, response: Response):
        refresh_cookie_name, csrf_cookie_name = _session_cookie_names(
            service.cookie_secure
        )
        refresh_token = request.cookies.get(refresh_cookie_name, "")
        csrf_cookie = request.cookies.get(csrf_cookie_name, "")
        csrf_header = request.headers.get("x-csrf-token", "")
        if not csrf_cookie or not hmac.compare_digest(csrf_cookie, csrf_header):
            raise HTTPException(403, "安全校验失败")
        tokens = service.refresh(
            refresh_token,
            csrf_header,
            ip_address=_client_ip(request),
            user_agent=request.headers.get("user-agent", ""),
        )
        return _session_response(
            response,
            tokens,
            service.cookie_secure,
            ws_ticket=service.issue_ws_ticket(
                tokens.user["id"], tokens.user["token_version"]
            ),
        )

    @router.post("/logout")
    def logout(request: Request, response: Response):
        refresh_cookie_name, csrf_cookie_name = _session_cookie_names(
            service.cookie_secure
        )
        csrf_cookie = request.cookies.get(csrf_cookie_name, "")
        csrf_header = request.headers.get("x-csrf-token", "")
        if csrf_cookie and not hmac.compare_digest(csrf_cookie, csrf_header):
            raise HTTPException(403, "安全校验失败")
        service.logout(request.cookies.get(refresh_cookie_name, ""))
        _clear_session_cookies(response, service.cookie_secure)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Clear-Site-Data"] = '"cache"'
        return {"status": "ok"}

    @router.get("/me")
    def me(request: Request):
        return service.user_from_request(request)

    @router.get("/invitation-code")
    def invitation_code(request: Request, response: Response):
        actor = service.user_from_request(request)
        response.headers["Cache-Control"] = "no-store"
        return service.invitation_code_for(actor)

    @router.post("/ws-ticket")
    def ws_ticket(request: Request):
        user = service.user_from_request(request)
        return {
            "ticket": service.issue_ws_ticket(
                user["id"],
                user["token_version"],
                str(user.get("perspective") or ""),
            ),
            "expires_in": 30,
        }

    @router.post("/presence")
    def web_presence(body: dict, request: Request, response: Response):
        actor = service.user_from_request(request)
        response.headers["Cache-Control"] = "no-store"
        return service.update_web_presence(
            actor,
            body.get("client_id", ""),
            body.get("active"),
        )

    @router.get("/admin/users")
    def users(request: Request, response: Response):
        actor = service.user_from_request(request)
        response.headers["Cache-Control"] = "no-store"
        return (
            service.list_users()
            if actor.get("role") == "super_admin"
            else service.owner_directory_for(actor)
        )

    @router.get("/admin/management-users")
    def management_users(request: Request, response: Response):
        actor = service.user_from_request(request)
        response.headers["Cache-Control"] = "no-store"
        return service.management_users_for(actor)

    @router.patch("/admin/users/{user_id}")
    def update_user(user_id: int, body: dict, request: Request):
        actor = service.user_from_request(request, super_admin=True)
        role = body.get("role")
        active = body.get("active")
        parent_admin_id = body.get("parent_admin_id", ...)
        if active is not None and not isinstance(active, bool):
            raise HTTPException(400, "active 必须为布尔值")
        if parent_admin_id is not ... and parent_admin_id is not None:
            try:
                parent_admin_id = int(parent_admin_id)
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, "直属一级代理无效") from exc
        return service.update_user(
            actor,
            user_id,
            role=str(role) if role is not None else None,
            active=active,
            parent_admin_id=parent_admin_id,
            ip_address=_client_ip(request),
        )

    @router.put("/admin/users/{user_id}/authorization-code")
    def set_authorization_code(user_id: int, body: dict, request: Request):
        actor = service.user_from_request(request, super_admin=True)
        return service.set_client_code(
            actor,
            user_id,
            str(body.get("code") or ""),
            ip_address=_client_ip(request),
        )

    @router.patch("/admin/users/{user_id}/authorization-code")
    def toggle_authorization_code(user_id: int, body: dict, request: Request):
        actor = service.user_from_request(request, super_admin=True)
        enabled = body.get("enabled")
        if not isinstance(enabled, bool):
            raise HTTPException(400, "enabled 必须为布尔值")
        return service.set_client_code_enabled(
            actor,
            user_id,
            enabled,
            ip_address=_client_ip(request),
        )

    @router.delete("/admin/users/{user_id}")
    def delete_user(user_id: int, request: Request):
        actor = service.user_from_request(request, super_admin=True)
        service.delete_user(actor, user_id, ip_address=_client_ip(request))
        return {"status": "deleted"}

    return router
