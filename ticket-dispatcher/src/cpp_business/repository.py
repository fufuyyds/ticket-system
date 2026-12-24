"""CPP 业务的独立 SQLite 持久层。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Iterator

from Crypto.Cipher import AES

from src.log_pages import read_log_page
from src.paths import CPP_BUSINESS_DB_PATH, CPP_SECRET_PATH
from src.booking_demand import booking_demand_key


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _decode(value: str | None, fallback):
    try:
        return json.loads(value or "")
    except (TypeError, ValueError):
        return fallback


class CppRepository:
    """把 CPP 全部状态收敛到一份专用数据库。"""

    def activity_deletion_scope(self, key: str) -> dict:
        from .activity_deletion import scope_for
        with self.connect() as db:
            return scope_for(self, db, key)

    def delete_activity_records(self, key: str, token: str) -> dict:
        from .activity_deletion import delete_records
        return delete_records(self, key, token)

    def marketplace_order_ids(self) -> set[str]:
        """跨平台共享闲鱼订单的保护列表，不受列表分页上限影响。"""
        with self.connect() as db:
            orders = {str(row[0]).strip() for row in db.execute("SELECT xianyu_order_id FROM cpp_tasks").fetchall()}
            for row in db.execute("SELECT task_json FROM cpp_task_audit_snapshots").fetchall():
                orders.add(str(_decode(row[0], {}).get("xianyu_order_id") or "").strip())
        return orders - {""}

    def __init__(self, path: str = CPP_BUSINESS_DB_PATH, *, secret_path: str | None = None):
        self.path = path
        self.secret_path = secret_path or (CPP_SECRET_PATH if path == CPP_BUSINESS_DB_PATH else f"{path}.key")
        self._secret = self._load_or_create_secret()
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self._init_schema()

    def _load_or_create_secret(self) -> bytes:
        configured = os.environ.get("CPP_SESSION_SECRET", "").strip()
        if configured:
            if len(configured) < 32:
                raise RuntimeError("CPP_SESSION_SECRET 至少需要 32 个字符")
            return configured.encode()
        path = os.path.abspath(self.secret_path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            with open(path, "rb") as stream:
                secret = stream.read().strip()
            if len(secret) < 32:
                raise RuntimeError("cpp_business.key 内容无效")
            os.chmod(path, 0o600)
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

    @staticmethod
    def _b64(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

    @staticmethod
    def _unb64(value: str) -> bytes:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))

    def _session_key(self) -> bytes:
        return hmac.new(self._secret, b"cpp-session-encryption-v1", hashlib.sha256).digest()

    def _password_key(self) -> bytes:
        """密码凭据和会话 Cookie 采用独立派生密钥，且都只存于 CPP 专用库。"""
        return hmac.new(self._secret, b"cpp-password-encryption-v1", hashlib.sha256).digest()

    def _encrypt_session(self, cookies: dict[str, str]) -> str:
        plaintext = _json(cookies).encode("utf-8")
        nonce = secrets.token_bytes(12)
        cipher = AES.new(self._session_key(), AES.MODE_GCM, nonce=nonce)
        cipher.update(b"cpp-session|1")
        ciphertext, tag = cipher.encrypt_and_digest(plaintext)
        return ".".join(("v1", self._b64(nonce), self._b64(ciphertext), self._b64(tag)))

    def _decrypt_session(self, encoded: str) -> dict[str, str]:
        try:
            version, nonce, ciphertext, tag = str(encoded or "").split(".")
            if version != "v1":
                return {}
            cipher = AES.new(self._session_key(), AES.MODE_GCM, nonce=self._unb64(nonce))
            cipher.update(b"cpp-session|1")
            value = json.loads(cipher.decrypt_and_verify(self._unb64(ciphertext), self._unb64(tag)).decode("utf-8"))
            return {str(key): str(item) for key, item in value.items()} if isinstance(value, dict) else {}
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            return {}

    def _encrypt_password(self, password: str) -> str:
        nonce = secrets.token_bytes(12)
        cipher = AES.new(self._password_key(), AES.MODE_GCM, nonce=nonce)
        cipher.update(b"cpp-password|1")
        ciphertext, tag = cipher.encrypt_and_digest(str(password).encode("utf-8"))
        return ".".join(("v1", self._b64(nonce), self._b64(ciphertext), self._b64(tag)))

    def _decrypt_password(self, encoded: str) -> str:
        try:
            version, nonce, ciphertext, tag = str(encoded or "").split(".")
            if version != "v1":
                return ""
            cipher = AES.new(self._password_key(), AES.MODE_GCM, nonce=self._unb64(nonce))
            cipher.update(b"cpp-password|1")
            return cipher.decrypt_and_verify(self._unb64(ciphertext), self._unb64(tag)).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return ""

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=5000")
        try:
            yield db
            db.commit()
        finally:
            db.close()

    def _init_schema(self) -> None:
        with self.connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS cpp_accounts (
                    account_id TEXT PRIMARY KEY,
                    owner_admin_id INTEGER NOT NULL,
                    phone TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    login_method TEXT NOT NULL,
                    buyers_json TEXT NOT NULL DEFAULT '[]',
                    session_ciphertext TEXT NOT NULL DEFAULT '',
                    password_ciphertext TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    last_login_at REAL NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS cpp_accounts_owner
                    ON cpp_accounts(owner_admin_id, updated_at DESC);

                CREATE TABLE IF NOT EXISTS cpp_sessions (
                    token_hash TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    owner_admin_id INTEGER NOT NULL,
                    expires_at REAL NOT NULL,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS cpp_tasks (
                    task_id TEXT PRIMARY KEY,
                    owner_admin_id INTEGER NOT NULL,
                    account_id TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    event_id TEXT NOT NULL DEFAULT '',
                    event_name TEXT NOT NULL,
                    session_name TEXT NOT NULL,
                    ticket_name TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    buyers_json TEXT NOT NULL,
                    buyer_ids_json TEXT NOT NULL DEFAULT '[]',
                    sale_time TEXT NOT NULL,
                    expected_revenue_cents INTEGER NOT NULL DEFAULT 0,
                    xianyu_order_id TEXT NOT NULL DEFAULT '',
                    order_id TEXT NOT NULL DEFAULT '',
                    worker_id TEXT NOT NULL DEFAULT '',
                    job_id TEXT NOT NULL DEFAULT '',
                    cloud_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL,
                    status_message TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS cpp_tasks_owner
                    ON cpp_tasks(owner_admin_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS cpp_tasks_phone
                    ON cpp_tasks(phone, created_at DESC);

                CREATE TABLE IF NOT EXISTS cpp_task_audit_snapshots (
                    task_id TEXT PRIMARY KEY,
                    owner_admin_id INTEGER NOT NULL,
                    task_json TEXT NOT NULL,
                    archived_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS cpp_task_audit_snapshots_owner
                    ON cpp_task_audit_snapshots(owner_admin_id, archived_at DESC);

                CREATE TABLE IF NOT EXISTS cpp_audit (
                    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_admin_id INTEGER NOT NULL,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target_type TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS cpp_audit_owner
                    ON cpp_audit(owner_admin_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS cpp_task_logs (
                    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    account_id TEXT NOT NULL,
                    line TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS cpp_task_logs_task
                    ON cpp_task_logs(task_id, log_id DESC);
                CREATE INDEX IF NOT EXISTS cpp_task_logs_account
                    ON cpp_task_logs(account_id, log_id DESC);

                CREATE TABLE IF NOT EXISTS cpp_ticket_catalog (
                    event_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    created_by INTEGER NOT NULL DEFAULT 0,
                    updated_by INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            columns = {row["name"] for row in db.execute("PRAGMA table_info(cpp_task_logs)")}
            if "source_event_uid" not in columns:
                db.execute("ALTER TABLE cpp_task_logs ADD COLUMN source_event_uid TEXT")
            if "source_line_index" not in columns:
                db.execute("ALTER TABLE cpp_task_logs ADD COLUMN source_line_index INTEGER")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS cpp_task_log_source "
                       "ON cpp_task_logs(source_event_uid, source_line_index) "
                       "WHERE source_event_uid IS NOT NULL")
            task_columns = {
                str(row["name"])
                for row in db.execute("PRAGMA table_info(cpp_tasks)").fetchall()
            }
            if "event_id" not in task_columns:
                db.execute("ALTER TABLE cpp_tasks ADD COLUMN event_id TEXT NOT NULL DEFAULT ''")
            if "xianyu_order_id" not in task_columns:
                db.execute("ALTER TABLE cpp_tasks ADD COLUMN xianyu_order_id TEXT NOT NULL DEFAULT ''")
            if "buyer_ids_json" not in task_columns:
                db.execute("ALTER TABLE cpp_tasks ADD COLUMN buyer_ids_json TEXT NOT NULL DEFAULT '[]'")
            if "demand_key" not in task_columns:
                db.execute("ALTER TABLE cpp_tasks ADD COLUMN demand_key TEXT NOT NULL DEFAULT ''")
            if "worker_id" not in task_columns:
                db.execute("ALTER TABLE cpp_tasks ADD COLUMN worker_id TEXT NOT NULL DEFAULT ''")
            if "job_id" not in task_columns:
                db.execute("ALTER TABLE cpp_tasks ADD COLUMN job_id TEXT NOT NULL DEFAULT ''")
            if "cloud_json" not in task_columns:
                db.execute("ALTER TABLE cpp_tasks ADD COLUMN cloud_json TEXT NOT NULL DEFAULT '{}'")
            account_columns = {
                str(row["name"])
                for row in db.execute("PRAGMA table_info(cpp_accounts)").fetchall()
            }
            if "buyers_json" not in account_columns:
                db.execute("ALTER TABLE cpp_accounts ADD COLUMN buyers_json TEXT NOT NULL DEFAULT '[]'")
            if "session_ciphertext" not in account_columns:
                db.execute("ALTER TABLE cpp_accounts ADD COLUMN session_ciphertext TEXT NOT NULL DEFAULT ''")
            if "password_ciphertext" not in account_columns:
                db.execute("ALTER TABLE cpp_accounts ADD COLUMN password_ciphertext TEXT NOT NULL DEFAULT ''")

    @staticmethod
    def account_id(phone: str) -> str:
        digest = hashlib.sha256(f"cpp:{phone}".encode()).hexdigest()[:18]
        return f"cpp_{digest}"

    def upsert_account(
        self,
        owner_admin_id: int,
        phone: str,
        method: str,
        display_name: str = "",
    ) -> dict:
        now = time.time()
        account_id = self.account_id(phone)
        supplied_name = str(display_name or "").strip()
        stored_name = supplied_name or f"CPP {phone[-4:]}"
        with self._lock, self.connect() as db:
            db.execute(
                """INSERT INTO cpp_accounts
                   (account_id, owner_admin_id, phone, display_name, login_method,
                    status, last_login_at, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, 'online', ?, ?, ?)
                   ON CONFLICT(account_id) DO UPDATE SET
                     owner_admin_id=excluded.owner_admin_id,
                     display_name=CASE WHEN ? THEN excluded.display_name ELSE cpp_accounts.display_name END,
                     login_method=excluded.login_method,
                     status='online', last_login_at=excluded.last_login_at,
                     updated_at=excluded.updated_at""",
                (
                    account_id, owner_admin_id, phone, stored_name, method,
                    now, now, now, bool(supplied_name),
                ),
            )
        return self.account(account_id)

    @staticmethod
    def _account(row) -> dict:
        if not row:
            return {}
        item = dict(row)
        item["buyers"] = _decode(item.pop("buyers_json", "[]"), [])
        item.pop("session_ciphertext", None)
        return item

    def account(self, account_id: str) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT * FROM cpp_accounts WHERE account_id=?", (account_id,)).fetchone()
        return self._account(row)

    def set_account_status(self, account_id: str, status: str) -> None:
        with self._lock, self.connect() as db:
            db.execute(
                "UPDATE cpp_accounts SET status=?, updated_at=? WHERE account_id=?",
                (status, time.time(), account_id),
            )

    def set_account_buyers(self, account_id: str, buyers: list[dict]) -> None:
        normalized = [
            {
                "id": str(item.get("id") or ""),
                "name": str(item.get("name") or "").strip(),
                "tel": str(item.get("tel") or "").strip(),
                "personal_id": str(item.get("personal_id") or "").strip(),
            }
            for item in buyers
            if isinstance(item, dict) and str(item.get("name") or "").strip()
        ]
        with self._lock, self.connect() as db:
            db.execute(
                "UPDATE cpp_accounts SET buyers_json=?, updated_at=? WHERE account_id=?",
                (_json(normalized), time.time(), account_id),
            )

    def set_account_display_name(self, account_id: str, display_name: str) -> None:
        normalized = str(display_name or "").strip()
        if not normalized:
            return
        with self._lock, self.connect() as db:
            db.execute(
                "UPDATE cpp_accounts SET display_name=?, updated_at=? WHERE account_id=?",
                (normalized, time.time(), account_id),
            )

    def set_account_session(self, account_id: str, cookies: dict[str, str]) -> None:
        encoded = self._encrypt_session(cookies) if cookies else ""
        with self._lock, self.connect() as db:
            db.execute(
                "UPDATE cpp_accounts SET session_ciphertext=?, updated_at=? WHERE account_id=?",
                (encoded, time.time(), str(account_id)),
            )

    def account_session(self, account_id: str) -> dict[str, str]:
        with self.connect() as db:
            row = db.execute(
                "SELECT session_ciphertext FROM cpp_accounts WHERE account_id=?",
                (str(account_id),),
            ).fetchone()
        return self._decrypt_session(str(row["session_ciphertext"] or "")) if row else {}

    def set_account_password(self, account_id: str, password: str) -> None:
        """仅保存密码登录账号的加密凭据，供 CPP 账号页刷新时自动续期。"""
        encoded = self._encrypt_password(password) if password else ""
        with self._lock, self.connect() as db:
            db.execute(
                "UPDATE cpp_accounts SET password_ciphertext=?, updated_at=? WHERE account_id=?",
                (encoded, time.time(), str(account_id)),
            )

    def account_password(self, account_id: str) -> str:
        with self.connect() as db:
            row = db.execute(
                "SELECT password_ciphertext FROM cpp_accounts WHERE account_id=?",
                (str(account_id),),
            ).fetchone()
        return self._decrypt_password(str(row["password_ciphertext"] or "")) if row else ""

    def delete_account(self, account_id: str) -> bool:
        """删除 CPP 登录账号和用户端会话，历史申请与审计继续保留。"""
        with self._lock, self.connect() as db:
            db.execute("DELETE FROM cpp_sessions WHERE account_id=?", (account_id,))
            cursor = db.execute("DELETE FROM cpp_accounts WHERE account_id=?", (account_id,))
            return bool(cursor.rowcount)

    def create_session(self, account: dict, ttl: int = 12 * 60 * 60) -> str:
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        now = time.time()
        with self._lock, self.connect() as db:
            db.execute("DELETE FROM cpp_sessions WHERE expires_at <= ?", (now,))
            db.execute(
                "INSERT INTO cpp_sessions VALUES (?, ?, ?, ?, ?)",
                (token_hash, account["account_id"], account["owner_admin_id"], now + ttl, now),
            )
        return token

    def session(self, token: str) -> dict:
        token_hash = hashlib.sha256(str(token or "").encode()).hexdigest()
        with self.connect() as db:
            row = db.execute(
                """SELECT s.*, a.phone, a.display_name, a.login_method, a.buyers_json, a.status
                   FROM cpp_sessions s JOIN cpp_accounts a USING(account_id)
                   WHERE s.token_hash=? AND s.expires_at>?""",
                (token_hash, time.time()),
            ).fetchone()
        return self._account(row)

    def delete_session(self, token: str) -> None:
        token_hash = hashlib.sha256(str(token or "").encode()).hexdigest()
        with self._lock, self.connect() as db:
            db.execute("DELETE FROM cpp_sessions WHERE token_hash=?", (token_hash,))

    def create_task(self, session: dict, body: dict) -> dict:
        task_id = f"cpp-task-{int(time.time() * 1000)}-{secrets.token_hex(3)}"
        now = time.time()
        buyers = [str(item).strip() for item in (body.get("buyers") or []) if str(item).strip()]
        buyer_ids = [str(item).strip() for item in (body.get("buyer_ids") or []) if str(item).strip()]
        quantity = max(1, min(int(body.get("quantity") or 1), 6))
        values = (
            task_id, int(session["owner_admin_id"]), session["account_id"], session["phone"],
            str(body.get("event_id") or "").strip(),
            str(body.get("event_name") or "").strip(), str(body.get("session_name") or "").strip(),
            str(body.get("ticket_name") or "").strip(), quantity, _json(buyers), _json(buyer_ids),
            str(body.get("sale_time") or "").strip(), max(0, int(body.get("expected_revenue_cents") or 0)),
            str(body.get("xianyu_order_id") or "").strip(),
            now, now,
            self._demand_key({**body, "owner_admin_id": session["owner_admin_id"], "account_id": session["account_id"]}),
        )
        if not values[5] or not values[6] or not values[7]:
            raise ValueError("请完整填写活动、场次和票档")
        with self._lock, self.connect() as db:
            db.execute(
                """INSERT INTO cpp_tasks
                   (task_id, owner_admin_id, account_id, phone, event_id, event_name, session_name,
                    ticket_name, quantity, buyers_json, buyer_ids_json, sale_time, expected_revenue_cents,
                    xianyu_order_id, status, created_at, updated_at, demand_key)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)""",
                values,
            )
        self.audit(session["owner_admin_id"], session["phone"], "task_submitted", "task", task_id, "CPP 用户提交抢票申请")
        return self.task(task_id)

    def update_matching_task_order(self, session: dict, body: dict) -> dict:
        """相同票务、票档和购买配置再次提交时，仅更新最近申请的闲鱼订单号。"""
        desired_event_id = str(body.get("event_id") or "").strip()
        desired_event_name = str(body.get("event_name") or "").strip()
        desired_session = str(body.get("session_name") or "").strip()
        desired_ticket = str(body.get("ticket_name") or "").strip()
        desired_quantity = max(1, min(int(body.get("quantity") or 1), 6))
        desired_buyers = sorted(
            str(item).strip() for item in (body.get("buyers") or []) if str(item).strip()
        )
        desired_buyer_ids = sorted(
            str(item).strip() for item in (body.get("buyer_ids") or []) if str(item).strip()
        )
        terminal = ("success", "failed", "rejected", "terminated", "cancelled")
        placeholders = ",".join("?" for _ in terminal)
        with self._lock, self.connect() as db:
            rows = db.execute(
                f"SELECT * FROM cpp_tasks WHERE account_id=? AND status NOT IN ({placeholders}) "
                "ORDER BY created_at DESC",
                (str(session["account_id"]), *terminal),
            ).fetchall()
            for row in rows:
                task = self._task(row)
                task_event_id = str(task.get("event_id") or "").strip()
                same_event = (
                    task_event_id == desired_event_id
                    if task_event_id and desired_event_id
                    else str(task.get("event_name") or "").strip() == desired_event_name
                )
                saved_buyer_ids = sorted(str(item).strip() for item in task.get("buyer_ids") or [])
                same_buyers = (
                    saved_buyer_ids == desired_buyer_ids
                    if saved_buyer_ids and desired_buyer_ids
                    else sorted(str(item).strip() for item in task.get("buyers") or []) == desired_buyers
                )
                if not (
                    same_event
                    and str(task.get("session_name") or "").strip() == desired_session
                    and str(task.get("ticket_name") or "").strip() == desired_ticket
                    and int(task.get("quantity") or 1) == desired_quantity
                    and same_buyers
                ):
                    continue
                changed_at = time.time()
                db.execute(
                    "UPDATE cpp_tasks SET xianyu_order_id=?, updated_at=? WHERE task_id=?",
                    (str(body.get("xianyu_order_id") or "").strip(), changed_at, task["task_id"]),
                )
                return {**task, "xianyu_order_id": str(body.get("xianyu_order_id") or "").strip(), "updated_at": changed_at}
        return {}

    @staticmethod
    def _task(row) -> dict:
        if not row:
            return {}
        item = dict(row)
        item["buyers"] = _decode(item.pop("buyers_json", "[]"), [])
        item["buyer_ids"] = _decode(item.pop("buyer_ids_json", "[]"), [])
        item["cloud"] = _decode(item.pop("cloud_json", "{}"), {})
        return item

    def _demand_key(self, task: dict) -> str:
        selected = {str(value) for value in task.get("buyer_ids") or []}
        if not selected:
            return ""
        account = self.account(str(task.get("account_id") or ""))
        buyers = [buyer for buyer in account.get("buyers") or [] if str(buyer.get("id")) in selected]
        if len(buyers) != len(selected):
            return ""
        return booking_demand_key(task, buyers, business="cpp")

    def backfill_demand_keys(self) -> int:
        """为升级前仍保留购买人资料的申请补充不可逆的需求身份。"""
        changed = 0
        for task in self.tasks(None, limit=2000):
            if task.get("demand_key"):
                continue
            key = self._demand_key(task)
            if key:
                with self._lock, self.connect() as db:
                    changed += db.execute(
                        "UPDATE cpp_tasks SET demand_key=? WHERE task_id=? AND demand_key=''",
                        (key, task["task_id"]),
                    ).rowcount
        return changed

    def task(self, task_id: str) -> dict:
        with self.connect() as db:
            return self._task(db.execute("SELECT * FROM cpp_tasks WHERE task_id=?", (task_id,)).fetchone())

    def task_by_job_id(self, job_id: str) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT * FROM cpp_tasks WHERE job_id=?", (str(job_id),)).fetchone()
        return self._task(row)

    def remove_task(self, task_id: str) -> bool:
        """仅删除 CPP 任务卡及其专属日志；审计记录保留可追溯性。"""
        with self._lock, self.connect() as db:
            task = self._task(db.execute(
                "SELECT * FROM cpp_tasks WHERE task_id=?", (str(task_id),)
            ).fetchone())
            if not task:
                return False
            db.execute(
                """INSERT INTO cpp_task_audit_snapshots
                   (task_id, owner_admin_id, task_json, archived_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(task_id) DO UPDATE SET
                     owner_admin_id=excluded.owner_admin_id,
                     task_json=excluded.task_json,
                     archived_at=excluded.archived_at""",
                (task["task_id"], int(task["owner_admin_id"]), _json(task), time.time()),
            )
            db.execute("DELETE FROM cpp_task_logs WHERE task_id=?", (str(task_id),))
            cursor = db.execute("DELETE FROM cpp_tasks WHERE task_id=?", (str(task_id),))
            return bool(cursor.rowcount)

    def record_archived_success(self, task_id: str, worker_id: str, order_id: str, confirmed_at: float) -> None:
        """释放并归档后仍保存迟到的成功回执，供发货和退款核对。"""
        with self._lock, self.connect() as db:
            row = db.execute(
                "SELECT task_json FROM cpp_task_audit_snapshots WHERE task_id=?", (task_id,),
            ).fetchone()
            if not row:
                return
            task = _decode(row["task_json"], {})
            if not task or (task.get("worker_id") and task["worker_id"] != worker_id):
                return
            already_succeeded = task.get("status") == "success"
            current_order = task.get("order_id") or ""
            if already_succeeded and (current_order or not order_id):
                return
            task.update(status="success", order_id=current_order or order_id,
                        status_message="CPP 抢票成功，结果已补回")
            db.execute("UPDATE cpp_task_audit_snapshots SET task_json=? WHERE task_id=?", (_json(task), task_id))
            if not already_succeeded:
                db.execute(
                    "INSERT INTO cpp_audit(owner_admin_id,actor,action,target_type,target_id,detail,created_at) "
                    "VALUES(?,'CPP Worker','task_success','task',?,?,?)",
                    (task["owner_admin_id"], task_id, order_id, confirmed_at or time.time()),
                )

    def refund_tasks(self, order_ids: list[str]) -> list[dict]:
        tasks = []
        with self.connect() as db:
            for start in range(0, len(order_ids), 300):
                batch = order_ids[start:start + 300]
                placeholders = ",".join("?" for _ in batch)
                tasks.extend(dict(row) for row in db.execute(
                    "SELECT task_id,owner_admin_id,xianyu_order_id,event_name,status,order_id "
                    f"FROM cpp_tasks WHERE TRIM(xianyu_order_id) IN ({placeholders})", batch,
                ))
                archived = db.execute(
                    "SELECT task_json FROM cpp_task_audit_snapshots "
                    f"WHERE TRIM(json_extract(task_json,'$.xianyu_order_id')) IN ({placeholders})", batch,
                )
                tasks.extend(_decode(row["task_json"], {}) for row in archived)
            task_ids = sorted({task["task_id"] for task in tasks})
            succeeded = set()
            for start in range(0, len(task_ids), 300):
                batch = task_ids[start:start + 300]
                placeholders = ",".join("?" for _ in batch)
                succeeded.update(row["target_id"] for row in db.execute(
                    "SELECT DISTINCT target_id FROM cpp_audit "
                    f"WHERE target_id IN ({placeholders}) AND target_type='task' "
                    "AND action='task_success'", batch,
                ))
            for task in tasks:
                task["result_success"] = task["task_id"] in succeeded
        return tasks

    def audit_tasks(self, owner_ids: set[int] | None, limit: int = 2000) -> list[dict]:
        """控制台的在途任务加上删除前冻结的审计事实，互不串到 B 站。"""
        live = self.tasks(owner_ids, limit=limit)
        query, args = "SELECT task_json, archived_at FROM cpp_task_audit_snapshots", []
        if owner_ids is not None:
            if not owner_ids:
                return live
            placeholders = ",".join("?" for _ in owner_ids)
            query += f" WHERE owner_admin_id IN ({placeholders})"
            args.extend(sorted(owner_ids))
        query += " ORDER BY archived_at DESC LIMIT ?"
        args.append(max(1, min(limit, 2000)))
        with self.connect() as db:
            archived = []
            for row in db.execute(query, args).fetchall():
                task = _decode(row["task_json"], {})
                if task:
                    task["audit_archived"] = True
                    task["audit_archived_at"] = row["archived_at"]
                    archived.append(task)
        tasks = [*live, *archived]
        # 订单确认时间来自不可变的 task_success 审计事实。释放云服务器会更新任务卡的
        # updated_at，不能让资源回收时间伪装成用户下单时间。
        task_ids = [str(task.get("task_id") or "") for task in tasks if task.get("task_id")]
        success_times: dict[str, float] = {}
        if task_ids:
            placeholders = ",".join("?" for _ in task_ids)
            with self.connect() as db:
                rows = db.execute(
                    f"""SELECT target_id, MAX(created_at) AS success_at
                        FROM cpp_audit
                        WHERE action='task_success' AND target_type='task'
                          AND target_id IN ({placeholders})
                        GROUP BY target_id""",
                    task_ids,
                ).fetchall()
            success_times = {
                str(row["target_id"]): float(row["success_at"])
                for row in rows if row["success_at"] is not None
            }
        for task in tasks:
            success_at = success_times.get(str(task.get("task_id") or ""))
            if success_at:
                task["success_at"] = success_at
        return sorted(
            tasks,
            key=lambda item: float(item.get("updated_at") or item.get("created_at") or 0),
            reverse=True,
        )[:max(1, min(limit, 2000))]

    def tasks(self, owner_ids: set[int] | None, account_id: str = "", limit: int = 500) -> list[dict]:
        query, args, clauses = "SELECT * FROM cpp_tasks", [], []
        if owner_ids is not None:
            if not owner_ids:
                return []
            placeholders = ",".join("?" for _ in owner_ids)
            clauses.append(f"owner_admin_id IN ({placeholders})")
            args.extend(sorted(owner_ids))
        if account_id:
            clauses.append("account_id=?")
            args.append(account_id)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at DESC LIMIT ?"
        args.append(max(1, min(limit, 2000)))
        with self.connect() as db:
            return [self._task(row) for row in db.execute(query, args).fetchall()]

    def pending_success_releases(self, limit: int = 3) -> list[dict]:
        """只读取成功后尚未释放的实例，重启时也能继续处理。"""
        with self.connect() as db:
            rows = db.execute(
                """SELECT * FROM cpp_tasks WHERE status='success'
                   AND json_extract(cloud_json,'$.release_reason')='job_success'
                   AND json_extract(cloud_json,'$.release_state') IN ('pending','retrying')
                   AND json_extract(cloud_json,'$.instance_id') <> ''
                   AND NOT coalesce(json_extract(cloud_json,'$.released_at'),0)
                   ORDER BY updated_at,task_id LIMIT ?""", (limit,),
            ).fetchall()
        return [self._task(row) for row in rows]

    def tasks_with_statuses(self, statuses: set[str]) -> list[dict]:
        """供CPP独立创建进程扫描状态，不受管理端列表条数限制。"""
        normalized = sorted({str(value) for value in statuses if str(value)})
        if not normalized:
            return []
        placeholders = ",".join("?" for _value in normalized)
        with self.connect() as db:
            rows = db.execute(
                f"SELECT * FROM cpp_tasks WHERE status IN ({placeholders}) ORDER BY updated_at, task_id",
                normalized,
            ).fetchall()
        return [self._task(row) for row in rows]

    def tasks_by_phone(self, phone: str, limit: int = 100) -> list[dict]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM cpp_tasks WHERE phone=? ORDER BY created_at DESC LIMIT ?",
                (str(phone), max(1, min(limit, 500))),
            ).fetchall()
        return [self._task(row) for row in rows]

    def accounts(self, owner_ids: set[int] | None) -> list[dict]:
        query, args = "SELECT * FROM cpp_accounts", []
        if owner_ids is not None:
            if not owner_ids:
                return []
            placeholders = ",".join("?" for _ in owner_ids)
            query += f" WHERE owner_admin_id IN ({placeholders})"
            args.extend(sorted(owner_ids))
        query += " ORDER BY updated_at DESC"
        with self.connect() as db:
            return [self._account(row) for row in db.execute(query, args).fetchall()]

    def account_ids(self, owner_ids: set[int] | None) -> set[str]:
        return {str(item["account_id"]) for item in self.accounts(owner_ids)}

    def catalog(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT event_id,display_name,created_at,updated_at,created_by,updated_by "
                "FROM cpp_ticket_catalog ORDER BY created_at DESC, event_id"
            ).fetchall()
        return [
            {**dict(row), "project_id": str(row["event_id"])}
            for row in rows
        ]

    def create_catalog_item(
        self,
        event_id: str,
        display_name: str,
        *,
        created_by: int = 0,
        now: float | None = None,
    ) -> dict | None:
        timestamp = float(now or time.time())
        with self._lock, self.connect() as db:
            try:
                db.execute(
                    """INSERT INTO cpp_ticket_catalog
                       (event_id,display_name,created_at,updated_at,created_by,updated_by)
                       VALUES (?,?,?,?,?,?)""",
                    (str(event_id), display_name, timestamp, timestamp, int(created_by or 0), 0),
                )
            except sqlite3.IntegrityError:
                return None
        return next((item for item in self.catalog() if item["project_id"] == str(event_id)), None)

    def rename_catalog_item(
        self,
        event_id: str,
        display_name: str,
        *,
        updated_by: int = 0,
        now: float | None = None,
    ) -> dict | None:
        timestamp = float(now or time.time())
        with self._lock, self.connect() as db:
            cursor = db.execute(
                """UPDATE cpp_ticket_catalog
                   SET display_name=?,updated_at=?,updated_by=? WHERE event_id=?""",
                (display_name, timestamp, int(updated_by or 0), str(event_id)),
            )
            if not cursor.rowcount:
                return None
        return next((item for item in self.catalog() if item["project_id"] == str(event_id)), None)

    def remove_catalog_item(self, event_id: str) -> bool:
        with self._lock, self.connect() as db:
            cursor = db.execute("DELETE FROM cpp_ticket_catalog WHERE event_id=?", (str(event_id),))
            return bool(cursor.rowcount)

    def event_from_tasks(self, event_id: str) -> dict:
        with self.connect() as db:
            rows = db.execute(
                """SELECT event_id,event_name,session_name,ticket_name
                   FROM cpp_tasks
                   WHERE event_id=? OR (event_id='' AND event_name=?)
                   ORDER BY updated_at DESC""",
                (str(event_id), str(event_id)),
            ).fetchall()
        if not rows:
            return {}
        return {
            "project_id": str(event_id),
            "name": str(rows[0]["event_name"] or event_id),
            "sessions": sorted({str(row["session_name"]) for row in rows if row["session_name"]}),
            "tickets": sorted({str(row["ticket_name"]) for row in rows if row["ticket_name"]}),
            "source": "cpp_tasks",
        }

    def update_task(self, task_id: str, status: str, message: str = "", order_id: str = "") -> dict:
        with self._lock, self.connect() as db:
            db.execute(
                """UPDATE cpp_tasks SET status=?, status_message=?,
                   order_id=CASE WHEN ?='' THEN order_id ELSE ? END, updated_at=? WHERE task_id=?""",
                (status, message, order_id, order_id, time.time(), task_id),
            )
        return self.task(task_id)

    def mark_task_job_started(self, task_id: str, job_id: str, worker_id: str) -> None:
        """只推进当前派发的作业，延迟的启动事件不能覆盖结果或云实例状态。"""
        if not job_id or not worker_id:
            return
        with self._lock, self.connect() as db:
            db.execute(
                "UPDATE cpp_tasks SET status='running',status_message=?,updated_at=? "
                "WHERE task_id=? AND status='dispatching' AND job_id=? AND worker_id=?",
                ("cppticket 1.0.9 已在 CPP 云服务器启动", time.time(), task_id, job_id, worker_id),
            )

    def update_task_execution(
        self,
        task_id: str,
        *,
        status: str,
        message: str = "",
        worker_id: str | None = None,
        job_id: str | None = None,
        cloud: dict | None = None,
        order_id: str = "",
    ) -> dict:
        fields = ["status=?", "status_message=?", "updated_at=?"]
        values: list = [str(status), str(message), time.time()]
        if worker_id is not None:
            fields.append("worker_id=?")
            values.append(str(worker_id))
        if job_id is not None:
            fields.append("job_id=?")
            values.append(str(job_id))
        if cloud is not None:
            fields.append("cloud_json=?")
            values.append(_json(cloud))
        if order_id:
            fields.append("order_id=?")
            values.append(str(order_id))
        values.append(str(task_id))
        with self._lock, self.connect() as db:
            db.execute(f"UPDATE cpp_tasks SET {', '.join(fields)} WHERE task_id=?", values)
        return self.task(task_id)

    def transition_task_execution(
        self,
        task_id: str,
        *,
        expected_statuses: set[str],
        status: str,
        message: str = "",
        worker_id: str | None = None,
        job_id: str | None = None,
        cloud: dict | None = None,
    ) -> dict:
        """按状态原子认领CPP执行迁移；并发调用最多一个成功。"""
        expected = sorted({str(value) for value in expected_statuses})
        if not expected:
            return {}
        fields = ["status=?", "status_message=?", "updated_at=?"]
        values: list = [str(status), str(message), time.time()]
        if worker_id is not None:
            fields.append("worker_id=?")
            values.append(str(worker_id))
        if job_id is not None:
            fields.append("job_id=?")
            values.append(str(job_id))
        if cloud is not None:
            fields.append("cloud_json=?")
            values.append(_json(cloud))
        placeholders = ",".join("?" for _value in expected)
        values.extend([str(task_id), *expected])
        with self._lock, self.connect() as db:
            cursor = db.execute(
                f"UPDATE cpp_tasks SET {', '.join(fields)} "
                f"WHERE task_id=? AND status IN ({placeholders})",
                values,
            )
            changed = bool(cursor.rowcount)
        return self.task(task_id) if changed else {}

    def update_task_submission(self, task_id: str, body: dict) -> dict:
        buyers = [str(item).strip() for item in (body.get("buyers") or []) if str(item).strip()]
        buyer_ids = [str(item).strip() for item in (body.get("buyer_ids") or []) if str(item).strip()]
        quantity = max(1, min(int(body.get("quantity") or 1), 6))
        previous = self.task(task_id)
        demand_key = self._demand_key({**previous, **body}) if previous else ""
        with self._lock, self.connect() as db:
            cursor = db.execute(
                """UPDATE cpp_tasks SET
                   event_id=?, event_name=?, session_name=?, ticket_name=?,
                   quantity=?, buyers_json=?, buyer_ids_json=?, sale_time=?, expected_revenue_cents=?,
                   xianyu_order_id=?, order_id='', status='pending',
                   status_message='用户已更新申请，等待审核', updated_at=?, demand_key=?
                   WHERE task_id=?""",
                (
                    str(body.get("event_id") or "").strip(),
                    str(body.get("event_name") or "").strip(),
                    str(body.get("session_name") or "").strip(),
                    str(body.get("ticket_name") or "").strip(),
                    quantity,
                    _json(buyers),
                    _json(buyer_ids),
                    str(body.get("sale_time") or "").strip(),
                    max(0, int(body.get("expected_revenue_cents") or 0)),
                    str(body.get("xianyu_order_id") or "").strip(),
                    time.time(),
                    demand_key,
                    str(task_id),
                ),
            )
            if not cursor.rowcount:
                return {}
        return self.task(task_id)

    def audit(self, owner_admin_id: int, actor: str, action: str, target_type: str, target_id: str, detail: str) -> None:
        with self._lock, self.connect() as db:
            db.execute(
                """INSERT INTO cpp_audit
                   (owner_admin_id, actor, action, target_type, target_id, detail, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (owner_admin_id, actor, action, target_type, target_id, detail, time.time()),
            )

    def append_task_logs(self, task_id: str, account_id: str, lines: list[str], *,
                         event_uid=None, ts=None, line_ts=None) -> None:
        """保留原始输出，同一消息重放时按来源及行序号去重。"""
        now = ts if ts is not None else time.time()
        times = line_ts or []
        rows = [
            (str(task_id), str(account_id), str(line),
             times[index] if index < len(times) else now, event_uid, index)
            for index, line in enumerate(lines) if line != ""
        ]
        if not rows:
            return
        with self._lock, self.connect() as db:
            db.executemany(
                "INSERT OR IGNORE INTO cpp_task_logs"
                "(task_id,account_id,line,created_at,source_event_uid,source_line_index) "
                "VALUES (?,?,?,?,?,?)", rows,
            )

    def task_log_page(self, task_id: str, **options) -> dict:
        with self.connect() as db:
            return read_log_page(db, task_id=task_id, **options)

    def account_logs(self, account_id: str, limit: int = 1000) -> list[str]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT line FROM cpp_task_logs WHERE account_id=? ORDER BY log_id DESC LIMIT ?",
                (str(account_id), max(1, min(int(limit), 1000))),
            ).fetchall()
        return [str(row["line"]) for row in reversed(rows)]

    def task_logs(self, task_id: str, limit: int = 1000) -> list[str]:
        """读取单个 CPP 任务日志，避免同账号的不同卡片互相污染。"""
        with self.connect() as db:
            rows = db.execute(
                "SELECT line FROM cpp_task_logs WHERE task_id=? ORDER BY log_id DESC LIMIT ?",
                (str(task_id), max(1, min(int(limit), 1000))),
            ).fetchall()
        return [str(row["line"]) for row in reversed(rows)]

    def clear_task_logs(self, task_id: str) -> None:
        """新云 Worker 接管前清空该任务的旧进程输出，与 B 站按 Worker 查看一致。"""
        with self._lock, self.connect() as db:
            db.execute("DELETE FROM cpp_task_logs WHERE task_id=?", (str(task_id),))

    def audits(self, owner_ids: set[int] | None, limit: int = 500) -> list[dict]:
        query, args = "SELECT * FROM cpp_audit", []
        if owner_ids is not None:
            if not owner_ids:
                return []
            placeholders = ",".join("?" for _ in owner_ids)
            query += f" WHERE owner_admin_id IN ({placeholders})"
            args.extend(sorted(owner_ids))
        query += " ORDER BY created_at DESC LIMIT ?"
        args.append(max(1, min(limit, 2000)))
        with self.connect() as db:
            return [dict(row) for row in db.execute(query, args).fetchall()]

    def revenue(self, owner_ids: set[int] | None) -> list[dict]:
        grouped: dict[str, dict] = {}
        for item in self.audit_tasks(owner_ids, limit=2000):
            if item["status"] != "success":
                continue
            row = grouped.setdefault(item["event_name"], {
                "event_name": item["event_name"], "orders": 0, "tickets": 0, "revenue_cents": 0,
            })
            row["orders"] += 1
            row["tickets"] += int(item["quantity"])
            row["revenue_cents"] += int(item["expected_revenue_cents"])
        return sorted(grouped.values(), key=lambda item: (-item["revenue_cents"], item["event_name"]))
