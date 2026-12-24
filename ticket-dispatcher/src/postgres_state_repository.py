"""PostgreSQL 高频运行状态 Adapter。

账号、公开申请和公开会话都按记录持久化。可变扩展字段保存在 JSONB 中，
高频筛选字段同时提升为普通列并建立索引，避免整表 JSON 扫描和整文件重写。
"""
from __future__ import annotations

import hashlib
import threading
import time
from copy import deepcopy
from typing import Callable

from .state_backend import state_database_url, state_pool_size


MAX_PUBLIC_TASKS = 2000
_POOL_LOCK = threading.Lock()
_POOL = None
_POOL_URL = ""
_SCHEMA_READY: set[str] = set()


def _imports():
    try:
        from psycopg.rows import dict_row
        from psycopg.types.json import Jsonb
        from psycopg_pool import ConnectionPool
    except ImportError as exc:  # pragma: no cover - 部署依赖缺失时的明确错误
        raise RuntimeError(
            "PostgreSQL 状态后端需要安装 requirements.txt 中的 psycopg"
        ) from exc
    return ConnectionPool, Jsonb, dict_row


def _pool():
    global _POOL, _POOL_URL
    url = state_database_url()
    with _POOL_LOCK:
        if _POOL is None or _POOL_URL != url:
            if _POOL is not None:
                _POOL.close()
            ConnectionPool, _, dict_row = _imports()
            _POOL = ConnectionPool(
                conninfo=url,
                min_size=1,
                max_size=state_pool_size(),
                open=True,
                kwargs={"autocommit": True, "row_factory": dict_row},
                timeout=10,
            )
            _POOL.wait(timeout=15)
            _POOL_URL = url
        return _POOL


def close_state_pool() -> None:
    global _POOL, _POOL_URL
    with _POOL_LOCK:
        if _POOL is not None:
            _POOL.close()
        _POOL = None
        _POOL_URL = ""
        _SCHEMA_READY.clear()


def ensure_runtime_state_schema() -> None:
    """幂等创建运行状态表；进程内每个数据库地址只执行一次。"""
    url = state_database_url()
    if url in _SCHEMA_READY:
        return
    with _POOL_LOCK:
        if url in _SCHEMA_READY:
            return
    pool = _pool()
    ddl = """
        CREATE TABLE IF NOT EXISTS runtime_accounts (
            account_id TEXT PRIMARY KEY,
            uid BIGINT NOT NULL DEFAULT 0,
            owner_admin_id BIGINT NOT NULL DEFAULT 0,
            program TEXT NOT NULL DEFAULT '',
            phone TEXT NOT NULL DEFAULT '',
            cookie_status TEXT NOT NULL DEFAULT 'unknown',
            updated_at DOUBLE PRECISION NOT NULL,
            data JSONB NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_runtime_accounts_uid
            ON runtime_accounts(uid) WHERE uid > 0;
        CREATE INDEX IF NOT EXISTS idx_runtime_accounts_owner
            ON runtime_accounts(owner_admin_id, account_id);

        CREATE TABLE IF NOT EXISTS runtime_public_tasks (
            sequence BIGSERIAL UNIQUE,
            task_id TEXT PRIMARY KEY,
            job_id TEXT NOT NULL DEFAULT '',
            account_id TEXT NOT NULL DEFAULT '',
            worker_id TEXT NOT NULL DEFAULT '',
            owner_admin_id BIGINT NOT NULL DEFAULT 0,
            phone TEXT NOT NULL DEFAULT '',
            phone_masked BOOLEAN NOT NULL DEFAULT FALSE,
            signature TEXT NOT NULL DEFAULT '',
            project_id BIGINT NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'queued',
            created_at DOUBLE PRECISION NOT NULL DEFAULT 0,
            updated_at DOUBLE PRECISION NOT NULL DEFAULT 0,
            data JSONB NOT NULL
        );
        ALTER TABLE runtime_public_tasks
            ADD COLUMN IF NOT EXISTS phone_masked BOOLEAN NOT NULL DEFAULT FALSE;
        CREATE INDEX IF NOT EXISTS idx_runtime_tasks_sequence
            ON runtime_public_tasks(sequence DESC);
        CREATE INDEX IF NOT EXISTS idx_runtime_tasks_account
            ON runtime_public_tasks(account_id, sequence DESC);
        CREATE INDEX IF NOT EXISTS idx_runtime_tasks_job
            ON runtime_public_tasks(job_id) WHERE job_id <> '';
        CREATE INDEX IF NOT EXISTS idx_runtime_tasks_worker
            ON runtime_public_tasks(worker_id) WHERE worker_id <> '';
        CREATE INDEX IF NOT EXISTS idx_runtime_tasks_owner_status
            ON runtime_public_tasks(owner_admin_id, status, sequence DESC);
        CREATE INDEX IF NOT EXISTS idx_runtime_tasks_phone_status
            ON runtime_public_tasks(phone, status, updated_at DESC);
        CREATE INDEX IF NOT EXISTS idx_runtime_tasks_masked_phone
            ON runtime_public_tasks(updated_at DESC) WHERE phone_masked;
        CREATE INDEX IF NOT EXISTS idx_runtime_tasks_signature
            ON runtime_public_tasks(signature, status, sequence DESC)
            WHERE signature <> '';

        CREATE TABLE IF NOT EXISTS runtime_public_sessions (
            token_hash TEXT PRIMARY KEY,
            account_id TEXT NOT NULL UNIQUE,
            owner_admin_id BIGINT NOT NULL DEFAULT 0,
            created_at DOUBLE PRECISION NOT NULL DEFAULT 0,
            last_seen DOUBLE PRECISION NOT NULL DEFAULT 0,
            data JSONB NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_runtime_sessions_last_seen
            ON runtime_public_sessions(last_seen);
        CREATE INDEX IF NOT EXISTS idx_runtime_sessions_owner
            ON runtime_public_sessions(owner_admin_id, last_seen DESC);
    """
    with pool.connection() as connection:
        connection.execute(ddl)
    with _POOL_LOCK:
        _SCHEMA_READY.add(url)


def runtime_state_counts() -> dict[str, int]:
    ensure_runtime_state_schema()
    with _pool().connection() as connection:
        return {
            "accounts": connection.execute(
                "SELECT count(*) AS count FROM runtime_accounts"
            ).fetchone()["count"],
            "tasks": connection.execute(
                "SELECT count(*) AS count FROM runtime_public_tasks"
            ).fetchone()["count"],
            "sessions": connection.execute(
                "SELECT count(*) AS count FROM runtime_public_sessions"
            ).fetchone()["count"],
        }


def probe_runtime_state() -> None:
    """供独立健康探针验证运行状态数据库和连接池。"""
    ensure_runtime_state_schema()
    with _pool().connection() as connection:
        connection.execute("SELECT 1").fetchone()


def _canonical_account_id(account_id: str, uid: int | str = 0) -> str:
    try:
        uid_number = int(uid or 0)
    except (TypeError, ValueError):
        uid_number = 0
    if uid_number > 0:
        return f"bili_{uid_number}"
    if account_id.startswith("public_bili_"):
        suffix = account_id.removeprefix("public_bili_")
        if suffix.isdigit():
            return f"bili_{suffix}"
    return account_id


def _integer(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _number(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _task_phone(record: dict) -> str:
    phone = str(
        record.get("query_phone")
        or record.get("account_phone")
        or record.get("contact_tel")
        or record.get("prefill_phone")
        or ""
    ).strip().replace(" ", "")
    if phone.startswith("+86"):
        phone = phone[3:]
    elif phone.startswith("86") and len(phone) == 13:
        phone = phone[2:]
    return phone


def _token_hash(token: str) -> str:
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


class PostgresAccountRepository:
    """账号按 account_id/uid 合并，单账号更新使用行锁。"""

    def __init__(self, _path: str = ""):
        ensure_runtime_state_schema()

    @staticmethod
    def _save(connection, record: dict) -> None:
        _, Jsonb, _ = _imports()
        now = time.time()
        connection.execute(
            """
            INSERT INTO runtime_accounts
                (account_id, uid, owner_admin_id, program, phone,
                 cookie_status, updated_at, data)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (account_id) DO UPDATE SET
                uid = EXCLUDED.uid,
                owner_admin_id = EXCLUDED.owner_admin_id,
                program = EXCLUDED.program,
                phone = EXCLUDED.phone,
                cookie_status = EXCLUDED.cookie_status,
                updated_at = EXCLUDED.updated_at,
                data = EXCLUDED.data
            """,
            (
                record["account_id"], _integer(record.get("uid")),
                _integer(record.get("owner_admin_id")),
                str(record.get("program") or ""), str(record.get("phone") or ""),
                str(record.get("cookie_status") or "unknown"), now, Jsonb(record),
            ),
        )

    def all_records(self) -> list[dict]:
        with _pool().connection() as connection:
            rows = connection.execute(
                "SELECT data FROM runtime_accounts ORDER BY account_id"
            ).fetchall()
        return [deepcopy(row["data"]) for row in rows]

    def get(self, account_id: str) -> dict | None:
        canonical = _canonical_account_id(str(account_id or ""))
        with _pool().connection() as connection:
            row = connection.execute(
                "SELECT data FROM runtime_accounts WHERE account_id = %s",
                (canonical,),
            ).fetchone()
        return deepcopy(row["data"]) if row else None

    def upsert(self, record: dict) -> dict:
        return self.upsert_many([record])[0]

    def upsert_many(self, records: list[dict]) -> list[dict]:
        saved: list[dict] = []
        if not records:
            return saved
        with _pool().connection() as connection, connection.transaction():
            for incoming in records:
                incoming = deepcopy(incoming)
                uid = _integer(incoming.get("uid"))
                account_id = _canonical_account_id(
                    str(incoming.get("account_id") or ""), uid
                )
                if not account_id:
                    raise ValueError("账号记录缺少 account_id")
                connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"runtime-account:{account_id}",),
                )
                rows = connection.execute(
                    """
                    SELECT account_id, data FROM runtime_accounts
                    WHERE account_id = %s OR (%s > 0 AND uid = %s)
                    FOR UPDATE
                    """,
                    (account_id, uid, uid),
                ).fetchall()
                previous: dict = {}
                old_ids: list[str] = []
                for row in rows:
                    previous.update(row["data"])
                    if row["account_id"] != account_id:
                        old_ids.append(row["account_id"])
                merged = {**previous, **incoming, "account_id": account_id}
                if not incoming.get("buyers") and previous.get("buyers"):
                    merged["buyers"] = previous["buyers"]
                if old_ids:
                    connection.execute(
                        "DELETE FROM runtime_accounts WHERE account_id = ANY(%s)",
                        (old_ids,),
                    )
                self._save(connection, merged)
                saved.append(deepcopy(merged))
        return saved

    def update_fields(self, account_id: str, fields: dict) -> bool:
        return bool(self.update_many_fields({account_id: fields}))

    def update_many_fields(self, updates: dict[str, dict]) -> set[str]:
        found: set[str] = set()
        if not updates:
            return found
        with _pool().connection() as connection, connection.transaction():
            for raw_id, fields in updates.items():
                account_id = _canonical_account_id(str(raw_id or ""))
                row = connection.execute(
                    "SELECT data FROM runtime_accounts WHERE account_id = %s FOR UPDATE",
                    (account_id,),
                ).fetchone()
                if not row:
                    continue
                merged = {**row["data"], **deepcopy(fields), "account_id": account_id}
                self._save(connection, merged)
                found.add(account_id)
        return found

    def remove(self, account_id: str) -> bool:
        canonical = _canonical_account_id(str(account_id or ""))
        with _pool().connection() as connection:
            result = connection.execute(
                "DELETE FROM runtime_accounts WHERE account_id = %s",
                (canonical,),
            )
            return result.rowcount > 0


class PostgresPublicTaskRepository:
    """公开申请按 task_id 行级读写，并为主要查询维度建立索引。"""

    def __init__(self, _path: str = ""):
        ensure_runtime_state_schema()

    @staticmethod
    def _save(connection, record: dict) -> None:
        _, Jsonb, _ = _imports()
        connection.execute(
            """
            INSERT INTO runtime_public_tasks
                (task_id, job_id, account_id, worker_id, owner_admin_id,
                 phone, phone_masked, signature, project_id, status,
                 created_at, updated_at, data)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (task_id) DO UPDATE SET
                job_id = EXCLUDED.job_id,
                account_id = EXCLUDED.account_id,
                worker_id = EXCLUDED.worker_id,
                owner_admin_id = EXCLUDED.owner_admin_id,
                phone = EXCLUDED.phone,
                phone_masked = EXCLUDED.phone_masked,
                signature = EXCLUDED.signature,
                project_id = EXCLUDED.project_id,
                status = EXCLUDED.status,
                created_at = EXCLUDED.created_at,
                updated_at = EXCLUDED.updated_at,
                data = EXCLUDED.data
            """,
            (
                str(record.get("task_id") or ""), str(record.get("job_id") or ""),
                str(record.get("account_id") or ""), str(record.get("worker_id") or ""),
                _integer(record.get("owner_admin_id")), _task_phone(record),
                "*" in _task_phone(record),
                str(record.get("signature") or ""), _integer(record.get("project_id")),
                str(record.get("status") or "queued"), _number(record.get("created_at")),
                _number(record.get("updated_at") or record.get("created_at")), Jsonb(record),
            ),
        )

    @staticmethod
    def _trim(connection) -> None:
        connection.execute(
            """
            DELETE FROM runtime_public_tasks
            WHERE sequence < COALESCE((
                SELECT sequence FROM runtime_public_tasks
                ORDER BY sequence DESC OFFSET %s LIMIT 1
            ), 0)
            """,
            (MAX_PUBLIC_TASKS - 1,),
        )

    def snapshot(self) -> list[dict]:
        with _pool().connection() as connection:
            rows = connection.execute(
                "SELECT data FROM runtime_public_tasks ORDER BY sequence"
            ).fetchall()
        return [deepcopy(row["data"]) for row in rows]

    def task_ids(self) -> set[str]:
        with _pool().connection() as connection:
            return {str(row["task_id"]) for row in connection.execute("SELECT task_id FROM runtime_public_tasks").fetchall()}

    def account_tasks(self, account_id: str) -> list[dict]:
        with _pool().connection() as connection:
            rows = connection.execute(
                """
                SELECT data FROM runtime_public_tasks
                WHERE account_id = %s ORDER BY sequence
                """,
                (str(account_id or ""),),
            ).fetchall()
        return [deepcopy(row["data"]) for row in rows]

    def list_tasks(
        self,
        *,
        statuses: set[str] | None = None,
        owner_ids: set[int] | None = None,
        limit: int | None = None,
        newest_first: bool = False,
    ) -> list[dict]:
        clauses: list[str] = []
        parameters: list[object] = []
        if statuses is not None:
            if not statuses:
                return []
            clauses.append("status = ANY(%s)")
            parameters.append(list(statuses))
        if owner_ids is not None:
            if not owner_ids:
                return []
            clauses.append("owner_admin_id = ANY(%s)")
            parameters.append(list(owner_ids))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        order = "DESC" if newest_first else "ASC"
        limit_sql = ""
        if limit is not None:
            limit_sql = " LIMIT %s"
            parameters.append(max(1, int(limit)))
        with _pool().connection() as connection:
            rows = connection.execute(
                "SELECT data FROM runtime_public_tasks"
                + where
                + f" ORDER BY sequence {order}"
                + limit_sql,
                parameters,
            ).fetchall()
        return [deepcopy(row["data"]) for row in rows]

    def find_task(self, task_id: str) -> dict | None:
        return self._find("task_id", task_id)

    def find_job(self, job_id: str) -> dict | None:
        return self._find("job_id", job_id)

    def _find(self, column: str, value: str) -> dict | None:
        if column not in {"task_id", "job_id"}:
            raise ValueError("不支持的申请查询字段")
        with _pool().connection() as connection:
            row = connection.execute(
                f"SELECT data FROM runtime_public_tasks WHERE {column} = %s "
                "ORDER BY sequence DESC LIMIT 1",
                (str(value or ""),),
            ).fetchone()
        return deepcopy(row["data"]) if row else None

    def active_signature(self, signature: str, statuses: set[str]) -> list[dict]:
        if not signature or not statuses:
            return []
        with _pool().connection() as connection:
            rows = connection.execute(
                """
                SELECT data FROM runtime_public_tasks
                WHERE signature = %s AND status = ANY(%s)
                ORDER BY sequence DESC
                """,
                (signature, list(statuses)),
            ).fetchall()
        return [deepcopy(row["data"]) for row in rows]

    def query_phone(
        self,
        phone: str,
        excluded_statuses: set[str],
        limit: int = 10,
    ) -> list[dict]:
        normalized = str(phone or "").strip().replace(" ", "")
        if normalized.startswith("+86"):
            normalized = normalized[3:]
        elif normalized.startswith("86") and len(normalized) == 13:
            normalized = normalized[2:]
        with _pool().connection() as connection:
            rows = connection.execute(
                """
                SELECT data FROM runtime_public_tasks
                WHERE NOT (status = ANY(%s))
                  AND phone = %s
                ORDER BY updated_at DESC, sequence DESC LIMIT %s
                """,
                (
                    list(excluded_statuses), normalized,
                    max(1, int(limit)),
                ),
            ).fetchall()
        return [deepcopy(row["data"]) for row in rows]

    def upsert(self, record: dict) -> dict:
        return self.upsert_many([record])[0]

    def upsert_many(self, records: list[dict]) -> list[dict]:
        results: list[dict] = []
        if not records:
            return results
        with _pool().connection() as connection, connection.transaction():
            for incoming in records:
                task_id = str(incoming.get("task_id") or "")
                if not task_id:
                    raise ValueError("申请记录缺少 task_id")
                connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"runtime-task:{task_id}",),
                )
                row = connection.execute(
                    "SELECT data FROM runtime_public_tasks WHERE task_id = %s FOR UPDATE",
                    (task_id,),
                ).fetchone()
                merged = {**(row["data"] if row else {}), **deepcopy(incoming)}
                self._save(connection, merged)
                results.append(deepcopy(merged))
            self._trim(connection)
        return results

    def transition(
        self,
        task_id: str,
        *,
        expected_statuses: set[str],
        status: str,
        fields: dict | None = None,
        remove_fields: set[str] | None = None,
    ) -> dict | None:
        transitioned = None
        with _pool().connection() as connection, connection.transaction():
            row = connection.execute(
                "SELECT data FROM runtime_public_tasks WHERE task_id = %s FOR UPDATE",
                (str(task_id or ""),),
            ).fetchone()
            if not row or str(row["data"].get("status") or "") not in expected_statuses:
                return None
            transitioned = deepcopy(row["data"])
            transitioned.update(deepcopy(fields or {}))
            for field in remove_fields or ():
                transitioned.pop(field, None)
            transitioned["status"] = status
            self._save(connection, transitioned)
        return transitioned

    def mutate_task(self, task_id: str, mutator: Callable[[dict], bool | None]) -> bool:
        return bool(self._mutate("task_id", task_id, mutator, first_only=True))

    def mutate_tasks(self, task_ids: set[str], mutator: Callable[[dict], bool | None]) -> None:
        if not task_ids:
            return
        _, Jsonb, _ = _imports()
        with _pool().connection() as connection, connection.transaction():
            rows = connection.execute(
                "SELECT task_id,data FROM runtime_public_tasks WHERE task_id=ANY(%s) "
                "ORDER BY task_id FOR UPDATE", (sorted(task_ids),),
            ).fetchall()
            changed = []
            for row in rows:
                record = row["data"]
                if mutator(record):
                    # 当前仅批量修改云操作与更新时间，其他索引列保持一致。
                    changed.append((Jsonb(record), _number(record.get("updated_at")), row["task_id"]))
            if changed:
                connection.cursor().executemany(
                    "UPDATE runtime_public_tasks SET data=%s,updated_at=%s WHERE task_id=%s", changed,
                )

    def pending_cloud_releases(self, limit: int, exclude: set[str]) -> list[dict]:
        with _pool().connection() as connection:
            rows = connection.execute(
                """
                SELECT data FROM runtime_public_tasks
                WHERE COALESCE(data->'cloud'->>'instance_id','') <> ''
                  AND data->'cloud'->>'instance_id' <> ALL(%s)
                  AND COALESCE(data->'cloud'->>'release_requested_at','0') NOT IN ('','0','0.0')
                  AND COALESCE(data->'cloud'->>'released_at','0') IN ('','0','0.0')
                  AND COALESCE(data->'cloud'->>'release_state','') <> 'failed'
                ORDER BY sequence LIMIT %s
                """, (sorted(exclude), limit),
            ).fetchall()
        return [row["data"] for row in rows]

    def mutate_job(self, job_id: str, mutator: Callable[[dict], bool | None]) -> bool:
        return bool(self._mutate("job_id", job_id, mutator, first_only=True))

    def mutate_worker(self, worker_id: str, mutator: Callable[[dict], bool | None]) -> int:
        return self._mutate("worker_id", worker_id, mutator, first_only=False)

    def _mutate(
        self,
        column: str,
        value: str,
        mutator: Callable[[dict], bool | None],
        *,
        first_only: bool,
    ) -> int:
        if column not in {"task_id", "job_id", "worker_id"}:
            raise ValueError("不支持的申请修改字段")
        changed = 0
        limit = " LIMIT 1" if first_only else ""
        with _pool().connection() as connection, connection.transaction():
            rows = connection.execute(
                f"SELECT task_id, data FROM runtime_public_tasks WHERE {column} = %s "
                f"ORDER BY sequence{limit} FOR UPDATE",
                (str(value or ""),),
            ).fetchall()
            for row in rows:
                record = deepcopy(row["data"])
                if mutator(record) is False:
                    continue
                self._save(connection, record)
                changed += 1
        return changed

    def update_account_owner(self, account_id: str, owner_admin_id: int) -> int:
        changed = 0
        with _pool().connection() as connection, connection.transaction():
            rows = connection.execute(
                """
                SELECT task_id, data FROM runtime_public_tasks
                WHERE account_id = %s AND owner_admin_id <> %s FOR UPDATE
                """,
                (str(account_id or ""), int(owner_admin_id)),
            ).fetchall()
            changed_at = time.time()
            for row in rows:
                record = deepcopy(row["data"])
                record["owner_admin_id"] = int(owner_admin_id)
                record["owner_changed_at"] = changed_at
                self._save(connection, record)
                changed += 1
        return changed

    def remove(self, task_id: str) -> bool:
        with _pool().connection() as connection:
            result = connection.execute(
                "DELETE FROM runtime_public_tasks WHERE task_id = %s",
                (str(task_id or ""),),
            )
            return result.rowcount > 0


class PostgresPublicSessionRepository:
    """公开会话按 token 哈希查询，同账号登录在行锁下合并并替换旧 token。"""

    def __init__(self, _path: str = "", *, touch_write_interval: float = 60.0):
        self.touch_write_interval = max(0.0, float(touch_write_interval))
        ensure_runtime_state_schema()

    def put(self, session: dict) -> dict:
        return self.put_many([session])[0]

    def put_many(self, sessions_to_save: list[dict]) -> list[dict]:
        results: list[dict] = []
        _, Jsonb, _ = _imports()
        with _pool().connection() as connection, connection.transaction():
            for incoming in sessions_to_save:
                saved = deepcopy(incoming)
                token = str(saved.get("token") or "")
                if not token:
                    raise ValueError("公开会话缺少 token")
                account_id = _canonical_account_id(
                    str(saved.get("account_id") or ""), saved.get("uid") or 0
                )
                if not account_id:
                    raise ValueError("公开会话缺少 account_id")
                connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"runtime-session:{account_id}",),
                )
                existing = connection.execute(
                    """
                    SELECT data FROM runtime_public_sessions
                    WHERE account_id = %s FOR UPDATE
                    """,
                    (account_id,),
                ).fetchone()
                previous = existing["data"] if existing else {}
                previous.pop("token", None)
                merged = {**previous, **saved, "token": token, "account_id": account_id}
                persisted = dict(merged)
                persisted.pop("token", None)
                connection.execute(
                    "DELETE FROM runtime_public_sessions WHERE account_id = %s",
                    (account_id,),
                )
                connection.execute(
                    """
                    INSERT INTO runtime_public_sessions
                        (token_hash, account_id, owner_admin_id, created_at, last_seen, data)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        _token_hash(token), account_id,
                        _integer(merged.get("owner_admin_id")),
                        _number(merged.get("created_at")),
                        _number(merged.get("last_seen")), Jsonb(persisted),
                    ),
                )
                results.append(deepcopy(merged))
        return results

    def touch(self, token: str, now: float | None = None) -> dict | None:
        token = str(token or "")
        if not token:
            return None
        touched_at = float(now if now is not None else time.time())
        _, Jsonb, _ = _imports()
        with _pool().connection() as connection, connection.transaction():
            row = connection.execute(
                """
                SELECT account_id, last_seen, data FROM runtime_public_sessions
                WHERE token_hash = %s FOR UPDATE
                """,
                (_token_hash(token),),
            ).fetchone()
            if not row:
                return None
            current = deepcopy(row["data"])
            current["token"] = token
            current["account_id"] = _canonical_account_id(
                str(current.get("account_id") or row["account_id"]),
                current.get("uid") or 0,
            )
            current["last_seen"] = touched_at
            if touched_at - _number(row["last_seen"]) >= self.touch_write_interval:
                persisted = dict(current)
                persisted.pop("token", None)
                connection.execute(
                    """
                    UPDATE runtime_public_sessions
                    SET account_id = %s, last_seen = %s, data = %s
                    WHERE token_hash = %s
                    """,
                    (
                        current["account_id"], touched_at, Jsonb(persisted),
                        _token_hash(token),
                    ),
                )
            return current

    def revoke(self, token: str) -> bool:
        token = str(token or "")
        if not token:
            return False
        with _pool().connection() as connection:
            result = connection.execute(
                "DELETE FROM runtime_public_sessions WHERE token_hash = %s",
                (_token_hash(token),),
            )
            return result.rowcount > 0
