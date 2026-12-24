"""PostgreSQL-backed audit/result store with the legacy ``Store`` contract.

The business methods stay in :mod:`src.store`; this module replaces the single
SQLite connection and process-wide lock with pooled, thread-local PostgreSQL
transactions.  Existing callers therefore keep one stable interface while
independent rows can execute concurrently.
"""
from __future__ import annotations

import contextlib
import re
import threading
from collections.abc import Iterator

from psycopg.rows import tuple_row

from .postgres_state_repository import _pool
from .state_backend import state_database_url
from .store import Store


_SCHEMA_LOCK = threading.Lock()
_SCHEMA_READY: set[str] = set()


class _NoopLock:
    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc, _traceback):
        return False


class _MemoryCursor:
    def __init__(self, rows: list[tuple], rowcount: int):
        self._rows = rows
        self._index = 0
        self.rowcount = rowcount

    def fetchone(self):
        if self._index >= len(self._rows):
            return None
        row = self._rows[self._index]
        self._index += 1
        return row

    def fetchall(self):
        rows = self._rows[self._index:]
        self._index = len(self._rows)
        return rows


def _postgres_sql(sql: str) -> str:
    statement = sql.strip()
    statement = statement.replace(
        "INSERT OR REPLACE INTO results ",
        "INSERT INTO results ",
    )
    if sql.strip().startswith("INSERT OR REPLACE INTO results"):
        statement += (
            " ON CONFLICT (job_id) DO UPDATE SET "
            "task_id=EXCLUDED.task_id,worker_id=EXCLUDED.worker_id,"
            "success=EXCLUDED.success,order_id=EXCLUDED.order_id,"
            "reason=EXCLUDED.reason,detail=EXCLUDED.detail,"
            "buyers_secured=EXCLUDED.buyers_secured,"
            "order_created_at=EXCLUDED.order_created_at,ts=EXCLUDED.ts"
        )
    elif sql.strip().startswith("INSERT OR IGNORE INTO results"):
        statement = statement.replace(
            "INSERT OR IGNORE INTO results ", "INSERT INTO results ", 1
        ) + " ON CONFLICT (job_id) DO NOTHING"
    elif sql.strip().startswith("INSERT OR IGNORE INTO worker_logs"):
        statement = statement.replace(
            "INSERT OR IGNORE INTO worker_logs ", "INSERT INTO worker_logs ", 1
        ) + " ON CONFLICT (source_event_uid,source_line_index) " \
            "WHERE source_event_uid IS NOT NULL DO NOTHING"
    elif sql.strip().startswith("INSERT OR REPLACE INTO audit_meta"):
        statement = statement.replace(
            "INSERT OR REPLACE INTO audit_meta ", "INSERT INTO audit_meta ", 1
        ) + " ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value"
    statement = statement.replace(
        "MAX(COALESCE(r.ts,0),COALESCE(a.started_at,0),COALESCE(a.created_at,0))",
        "GREATEST(COALESCE(r.ts,0),COALESCE(a.started_at,0),COALESCE(a.created_at,0))",
    )
    return re.sub(r"\?", "%s", statement)


class _PostgresConnectionFacade:
    """Expose the small sqlite3 connection surface used by ``Store``."""

    def __init__(self, local: threading.local):
        self._local = local

    def _connection(self):
        connection = getattr(self._local, "connection", None)
        if connection is None:
            raise RuntimeError("PostgresStore statement executed outside a transaction")
        return connection

    def execute(self, sql: str, params=()):
        cursor = self._connection().cursor(row_factory=tuple_row)
        cursor.execute(_postgres_sql(sql), tuple(params or ()))
        rows = cursor.fetchall() if cursor.description is not None else []
        result = _MemoryCursor(rows, cursor.rowcount)
        cursor.close()
        return result

    def executemany(self, sql: str, params):
        cursor = self._connection().cursor(row_factory=tuple_row)
        cursor.executemany(_postgres_sql(sql), list(params))
        result = _MemoryCursor([], cursor.rowcount)
        cursor.close()
        return result

    def commit(self):
        # The outer Store method boundary commits the transaction.
        return None

    def rollback(self):
        connection = self._connection()
        connection.execute("ROLLBACK")
        self._local.rolled_back = True

    def close(self):
        return None


class PostgresStore(Store):
    """PostgreSQL 调度审计存储，使用独立事务处理并发请求。"""

    def _correct_runtime_order_ids(self, task_ids, old_id, new_id):
        import json
        placeholders = ",".join("?" for _ in task_ids)
        # 审计与运行记录在同一事务内加锁，避免并发编辑互相覆盖。
        archived = self.conn.execute(
            f"SELECT xianyu_order_id FROM audit_applications WHERE task_id IN ({placeholders}) FOR UPDATE",
            tuple(task_ids),
        ).fetchall()
        if any(str(row[0] or "").strip() != old_id for row in archived):
            raise ValueError("订单记录已变化，请刷新后再修改")
        rows = self.conn.execute(
            f"SELECT task_id,data FROM runtime_public_tasks WHERE task_id IN ({placeholders}) FOR UPDATE",
            tuple(task_ids),
        ).fetchall()
        for task_id, data in rows:
            previous = str(data.get("xianyu_order_id") or (data.get("assign_body") or {}).get("xianyu_order_id") or "").strip()
            if previous != old_id:
                raise ValueError("订单记录已变化，请刷新后再修改")
            data["xianyu_order_id"] = new_id
            if isinstance(data.get("assign_body"), dict):
                data["assign_body"]["xianyu_order_id"] = new_id
            self.conn.execute("UPDATE runtime_public_tasks SET data=?::jsonb WHERE task_id=?", (json.dumps(data), task_id))

    def _delete_activity_runtime(self, scope):
        from .activity_deletion import fingerprint
        from .activity_deletion import ActivityChanged
        # 先锁住已确认的任务，避免确认后被并发审批的任务失去服务器记录。
        for task in scope["public_tasks"]:
            row = self.conn.execute("SELECT data FROM runtime_public_tasks WHERE task_id=? FOR UPDATE", (task["task_id"],)).fetchone()
            if not row or fingerprint(row[0]) != fingerprint(task):
                raise ActivityChanged("活动任务已变化，请重新打开删除菜单")
        for task in scope["public_tasks"]:
            self.conn.execute("DELETE FROM runtime_public_tasks WHERE task_id=?", (task["task_id"],))
        self.conn.execute(
            "UPDATE runtime_accounts SET data=jsonb_set(data,'{activity_project_id}','0'::jsonb) "
            "WHERE data->>'activity_project_id'=?", (str(scope["project_id"]),),
        )

    def __init__(self, _db_path: str | None = None):
        self.db_path = "postgresql"
        self._lock = _NoopLock()
        self._local = threading.local()
        self.conn = _PostgresConnectionFacade(self._local)
        self._init_tables()

    @contextlib.contextmanager
    def _transaction(self) -> Iterator[None]:
        depth = int(getattr(self._local, "depth", 0))
        if depth:
            self._local.depth = depth + 1
            try:
                yield
            finally:
                self._local.depth -= 1
            return

        with _pool().connection() as connection:
            self._local.connection = connection
            self._local.depth = 1
            self._local.rolled_back = False
            connection.execute("BEGIN")
            try:
                yield
                if not self._local.rolled_back:
                    connection.execute("COMMIT")
            except BaseException:
                if not self._local.rolled_back:
                    connection.execute("ROLLBACK")
                raise
            finally:
                self._local.connection = None
                self._local.depth = 0
                self._local.rolled_back = False

    def _init_tables(self):
        url = state_database_url()
        if url in _SCHEMA_READY:
            return
        with _SCHEMA_LOCK:
            if url in _SCHEMA_READY:
                return
            ddl = """
                CREATE TABLE IF NOT EXISTS attempts (
                    job_id TEXT PRIMARY KEY, task_id TEXT, worker_id TEXT NOT NULL,
                    program TEXT, buyer_ids TEXT, created_at DOUBLE PRECISION,
                    started_at DOUBLE PRECISION, project_id BIGINT, project_name TEXT,
                    screen_id BIGINT, sku_id BIGINT, ticket_count BIGINT,
                    screen_name TEXT, sku_desc TEXT, pay_money BIGINT,
                    account_id TEXT, account_label TEXT, owner_admin_id BIGINT,
                    buyer_names TEXT, deadline DOUBLE PRECISION,
                    output_completed_at DOUBLE PRECISION
                );
                CREATE TABLE IF NOT EXISTS results (
                    job_id TEXT PRIMARY KEY, task_id TEXT, worker_id TEXT NOT NULL,
                    success BIGINT NOT NULL, order_id TEXT, reason TEXT, detail TEXT,
                    buyers_secured TEXT, order_created_at DOUBLE PRECISION,
                    ts DOUBLE PRECISION
                );
                CREATE TABLE IF NOT EXISTS worker_events (
                    id BIGSERIAL PRIMARY KEY, worker_id TEXT NOT NULL,
                    event TEXT NOT NULL, detail TEXT, owner_admin_id BIGINT,
                    ts DOUBLE PRECISION
                );
                CREATE TABLE IF NOT EXISTS operation_events (
                    id BIGSERIAL PRIMARY KEY, action TEXT NOT NULL, label TEXT,
                    task_id TEXT, worker_id TEXT, detail TEXT,
                    owner_admin_id BIGINT, ts DOUBLE PRECISION
                );
                CREATE TABLE IF NOT EXISTS audit_applications (
                    task_id TEXT PRIMARY KEY, source TEXT, label TEXT,
                    created_at DOUBLE PRECISION, updated_at DOUBLE PRECISION,
                    project_id BIGINT, project_name TEXT, deadline DOUBLE PRECISION,
                    screen_id BIGINT, sku_id BIGINT, ticket_count BIGINT,
                    screen_name TEXT, sku_desc TEXT, pay_money BIGINT,
                    account_id TEXT, account_label TEXT, owner_admin_id BIGINT,
                    buyer_names TEXT, status TEXT, job_id TEXT, worker_id TEXT,
                    xianyu_order_id TEXT
                );
                CREATE TABLE IF NOT EXISTS worker_logs (
                    id BIGSERIAL PRIMARY KEY, worker_id TEXT NOT NULL, job_id TEXT,
                    task_id TEXT, line TEXT NOT NULL, ts DOUBLE PRECISION,
                    source_event_uid TEXT, source_line_index BIGINT
                );
                CREATE TABLE IF NOT EXISTS audit_meta (
                    key TEXT PRIMARY KEY, value DOUBLE PRECISION
                );
                CREATE TABLE IF NOT EXISTS bilibili_follow_targets (
                    owner_admin_id BIGINT NOT NULL, uid TEXT NOT NULL,
                    username TEXT NOT NULL, PRIMARY KEY (owner_admin_id, uid)
                );
                CREATE TABLE IF NOT EXISTS order_status_history (
                    account_id TEXT NOT NULL, order_id TEXT NOT NULL, status BIGINT,
                    refund_status BIGINT DEFAULT 0, status_text TEXT, state TEXT,
                    ctime TEXT, refreshed_at DOUBLE PRECISION NOT NULL,
                    PRIMARY KEY (account_id, order_id)
                );
                CREATE INDEX IF NOT EXISTS idx_results_ts ON results(ts);
                CREATE INDEX IF NOT EXISTS idx_worker_logs_worker_ts ON worker_logs(worker_id, ts);
                CREATE INDEX IF NOT EXISTS idx_worker_logs_worker_id ON worker_logs(worker_id, id);
                CREATE INDEX IF NOT EXISTS idx_worker_logs_job_id ON worker_logs(job_id);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_worker_logs_source_event
                    ON worker_logs(source_event_uid,source_line_index)
                    WHERE source_event_uid IS NOT NULL;
                CREATE INDEX IF NOT EXISTS idx_operation_events_ts ON operation_events(ts);
                CREATE INDEX IF NOT EXISTS idx_audit_applications_created_at ON audit_applications(created_at);
                CREATE INDEX IF NOT EXISTS idx_audit_applications_owner ON audit_applications(owner_admin_id);
                CREATE INDEX IF NOT EXISTS idx_order_status_history_refreshed_at ON order_status_history(refreshed_at);
                CREATE INDEX IF NOT EXISTS idx_attempts_owner_admin_id ON attempts(owner_admin_id);
                CREATE INDEX IF NOT EXISTS idx_worker_events_owner_admin_id ON worker_events(owner_admin_id);
                CREATE INDEX IF NOT EXISTS idx_operation_events_owner_admin_id ON operation_events(owner_admin_id);
                ALTER TABLE attempts ADD COLUMN IF NOT EXISTS demand_key TEXT NOT NULL DEFAULT '';
                ALTER TABLE audit_applications ADD COLUMN IF NOT EXISTS demand_key TEXT NOT NULL DEFAULT '';
            """
            with _pool().connection() as connection:
                connection.execute(ddl)
            _SCHEMA_READY.add(url)

    def record_dispatch_result(self, result, *, request_release: bool, confirmation=None) -> bool:
        """回执、任务、确认日志和释放请求同事务提交，避免崩溃后只留下审计记录。"""
        from .postgres_state_repository import PostgresPublicTaskRepository
        from .public_task_state import apply_public_task_result

        repository = PostgresPublicTaskRepository()
        with self._transaction():
            if not self.record_result(result):
                return False
            if confirmation and not self.record_worker_log_events([confirmation]):
                return False
            connection = self._local.connection
            row = connection.execute(
                "SELECT data FROM runtime_public_tasks WHERE job_id=%s "
                "ORDER BY sequence DESC LIMIT 1 FOR UPDATE", (result.job_id,),
            ).fetchone()
            if row and result.job_id:
                task = row["data"]
                if apply_public_task_result(task, result, request_release=request_release):
                    repository._save(connection, task)
        return True

    def count_table(self, table: str) -> int:
        allowed = {
            "attempts", "results", "worker_events", "operation_events",
            "audit_applications", "worker_logs", "audit_meta",
            "order_status_history",
            "bilibili_follow_targets",
        }
        if table not in allowed:
            raise ValueError("unknown audit table")
        with _pool().connection() as connection:
            return int(connection.execute(
                f'SELECT count(*) AS count FROM "{table}"'
            ).fetchone()["count"])

    def truncate_for_test(self) -> None:
        with _pool().connection() as connection:
            connection.execute(
                "TRUNCATE bilibili_follow_targets,order_status_history,audit_meta,worker_logs,"
                "audit_applications,operation_events,worker_events,results,attempts "
                "RESTART IDENTITY"
            )

    def close(self):
        # The shared application pool is closed by close_state_pool().
        return None
