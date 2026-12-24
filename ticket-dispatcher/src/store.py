"""SQLite 兼容存储：attempts / results / worker_events。

Collector 线程消费结果时写入，供历史/审计。文件路径：config/scheduler.db（自动创建）。
生产并发环境由 ``PostgresStore`` 复用本模块业务契约；该实现只用于开发和紧急回滚。
"""
from __future__ import annotations
import json
import logging
import os
import re
import sqlite3
import threading
import time
from collections.abc import Iterable
from functools import wraps
from typing import Optional

from .log_pages import read_log_page
from .models import AttemptResult, Job
from .paths import SCHEDULER_DB_PATH
from .timeutil import parse_cst_str
from .booking_demand import booking_demand_key

log = logging.getLogger("store")

DB_PATH = SCHEDULER_DB_PATH


def _project_title_from_attempt(row: dict) -> str:
    """从旧任务标签中去掉场次、票档后恢复活动名。"""
    for field in ("project_name", "label", "attempt_task_id", "task_id"):
        title = str(row.get(field) or "").strip()
        if not title or re.fullmatch(r"(?:utask|cpp-task)-\d{10,}-[a-zA-Z0-9]+", title):
            continue
        if field == "project_name":
            return title
        for suffix in (row.get("sku_desc"), row.get("screen_name")):
            suffix = str(suffix or "").strip()
            if suffix and title.endswith(suffix):
                title = title[:-len(suffix)].rstrip(" -·")
        if title:
            return title
    return ""


def _enrich_project_names(rows: list[dict]) -> list[dict]:
    """同一 project_id 统一使用最具体的活动名，兼容升级前的简称记录。"""
    titles: dict[int, tuple[int, int, str]] = {}
    for row in rows:
        project_id = int(row.get("project_id") or 0)
        if not project_id:
            continue
        title = _project_title_from_attempt(row)
        if not title:
            continue
        candidate = (1 if row.get("project_name") else 0, len(title), title)
        if candidate[:2] > titles.get(project_id, (-1, -1, ""))[:2]:
            titles[project_id] = candidate
    for row in rows:
        project_id = int(row.get("project_id") or 0)
        resolved = titles.get(project_id)
        if resolved:
            row["project_name"] = resolved[2]
    return rows


def _serialized(method):
    """SQLite 串行执行；支持并发后端在同一方法边界管理事务。"""
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            transaction = getattr(self, "_transaction", None)
            if transaction is None:
                return method(self, *args, **kwargs)
            with transaction():
                return method(self, *args, **kwargs)
    return wrapper


class Store:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or DB_PATH
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._init_tables()

    @_serialized
    def _init_tables(self):
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS attempts (
                job_id        TEXT PRIMARY KEY,
                task_id       TEXT,
                worker_id     TEXT NOT NULL,
                program       TEXT,
                buyer_ids     TEXT,
                created_at    REAL,
                started_at    REAL,
                project_id    INTEGER,
                project_name  TEXT,
                screen_id     INTEGER,
                sku_id        INTEGER,
                ticket_count  INTEGER,
                pay_money     INTEGER,
                account_id    TEXT,
                account_label TEXT,
                owner_admin_id INTEGER,
                buyer_names   TEXT,
                deadline      REAL,
                output_completed_at REAL
            );
            CREATE TABLE IF NOT EXISTS results (
                job_id          TEXT PRIMARY KEY,
                task_id         TEXT,
                worker_id       TEXT NOT NULL,
                success         INTEGER NOT NULL,
                order_id        TEXT,
                reason          TEXT,
                detail          TEXT,
                buyers_secured  TEXT,
                order_created_at REAL,
                ts              REAL
            );
            CREATE TABLE IF NOT EXISTS worker_events (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                worker_id   TEXT NOT NULL,
                event       TEXT NOT NULL,
                detail      TEXT,
                owner_admin_id INTEGER,
                ts          REAL
            );
            CREATE TABLE IF NOT EXISTS operation_events (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                action      TEXT NOT NULL,
                label       TEXT,
                task_id     TEXT,
                worker_id   TEXT,
                detail      TEXT,
                owner_admin_id INTEGER,
                ts          REAL
            );
            CREATE TABLE IF NOT EXISTS audit_applications (
                task_id        TEXT PRIMARY KEY,
                source         TEXT,
                label          TEXT,
                created_at     REAL,
                updated_at     REAL,
                project_id     INTEGER,
                project_name   TEXT,
                deadline       REAL,
                screen_id      INTEGER,
                sku_id         INTEGER,
                ticket_count   INTEGER,
                screen_name    TEXT,
                sku_desc       TEXT,
                pay_money      INTEGER,
                account_id     TEXT,
                account_label  TEXT,
                owner_admin_id INTEGER,
                buyer_names    TEXT,
                status         TEXT,
                job_id         TEXT,
                worker_id      TEXT,
                xianyu_order_id TEXT
            );
            CREATE TABLE IF NOT EXISTS worker_logs (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                worker_id   TEXT NOT NULL,
                job_id      TEXT,
                task_id     TEXT,
                line        TEXT NOT NULL,
                ts          REAL,
                source_event_uid TEXT,
                source_line_index INTEGER
            );
            CREATE TABLE IF NOT EXISTS audit_meta (
                key         TEXT PRIMARY KEY,
                value       REAL
            );
            CREATE TABLE IF NOT EXISTS bilibili_follow_targets (
                owner_admin_id BIGINT NOT NULL,
                uid TEXT NOT NULL,
                username TEXT NOT NULL,
                PRIMARY KEY (owner_admin_id, uid)
            );
            CREATE TABLE IF NOT EXISTS order_status_history (
                account_id  TEXT NOT NULL,
                order_id    TEXT NOT NULL,
                status      INTEGER,
                refund_status INTEGER DEFAULT 0,
                status_text TEXT,
                state       TEXT,
                ctime       TEXT,
                refreshed_at REAL NOT NULL,
                PRIMARY KEY (account_id, order_id)
            );
            CREATE INDEX IF NOT EXISTS idx_results_ts ON results(ts);
            CREATE INDEX IF NOT EXISTS idx_worker_logs_worker_ts ON worker_logs(worker_id, ts);
            CREATE INDEX IF NOT EXISTS idx_worker_logs_worker_id ON worker_logs(worker_id, id);
            CREATE INDEX IF NOT EXISTS idx_worker_logs_job_id ON worker_logs(job_id);
            CREATE INDEX IF NOT EXISTS idx_operation_events_ts ON operation_events(ts);
            CREATE INDEX IF NOT EXISTS idx_audit_applications_created_at ON audit_applications(created_at);
            CREATE INDEX IF NOT EXISTS idx_audit_applications_owner ON audit_applications(owner_admin_id);
            CREATE INDEX IF NOT EXISTS idx_order_status_history_refreshed_at ON order_status_history(refreshed_at);
        """)
        # 迁移：老库的 results 表没有 detail 列，补上（已存在则忽略）
        try:
            self.conn.execute("ALTER TABLE results ADD COLUMN detail TEXT")
        except sqlite3.OperationalError:
            pass  # duplicate column name —— 已是新库
        try:
            self.conn.execute("ALTER TABLE results ADD COLUMN order_created_at REAL")
        except sqlite3.OperationalError:
            pass
        for col in ("source_event_uid TEXT", "source_line_index INTEGER"):
            try:
                self.conn.execute(f"ALTER TABLE worker_logs ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass
        self.conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_worker_logs_source_event "
            "ON worker_logs(source_event_uid,source_line_index) "
            "WHERE source_event_uid IS NOT NULL"
        )
        # 迁移：老库的 attempts 表缺审计列，逐列补上
        for col, decl in (
            ("started_at", "REAL"),
            ("project_id", "INTEGER"), ("project_name", "TEXT"),
            ("screen_id", "INTEGER"), ("sku_id", "INTEGER"),
            ("ticket_count", "INTEGER"),
            ("screen_name", "TEXT"), ("sku_desc", "TEXT"),
            ("pay_money", "INTEGER"), ("account_id", "TEXT"), ("account_label", "TEXT"),
            ("owner_admin_id", "INTEGER"), ("buyer_names", "TEXT"), ("deadline", "REAL"),
            ("output_completed_at", "REAL"),
            ("demand_key", "TEXT NOT NULL DEFAULT ''"),
        ):
            try:
                self.conn.execute(f"ALTER TABLE attempts ADD COLUMN {col} {decl}")
            except sqlite3.OperationalError:
                pass  # duplicate column name —— 已是新库
        for table in ("worker_events", "operation_events"):
            try:
                self.conn.execute(
                    f"ALTER TABLE {table} ADD COLUMN owner_admin_id INTEGER"
                )
            except sqlite3.OperationalError:
                pass  # duplicate column name —— 已是新库
        try:
            self.conn.execute("ALTER TABLE audit_applications ADD COLUMN label TEXT")
        except sqlite3.OperationalError:
            pass
        try:
            self.conn.execute("ALTER TABLE audit_applications ADD COLUMN worker_id TEXT")
        except sqlite3.OperationalError:
            pass
        try:
            self.conn.execute("ALTER TABLE audit_applications ADD COLUMN xianyu_order_id TEXT")
        except sqlite3.OperationalError:
            pass
        try:
            self.conn.execute("ALTER TABLE audit_applications ADD COLUMN demand_key TEXT NOT NULL DEFAULT ''")
        except sqlite3.OperationalError:
            pass
        try:
            self.conn.execute(
                "ALTER TABLE order_status_history "
                "ADD COLUMN refund_status INTEGER DEFAULT 0"
            )
        except sqlite3.OperationalError:
            pass
        # 升级前的事件没有显式归属；只要仍有 attempt，就从持久化 Worker
        # 关系回填。找不到归属的旧记录继续由 API 视为超级管理员历史数据。
        for table in ("worker_events", "operation_events"):
            self.conn.execute(
                f"UPDATE {table} SET owner_admin_id=("
                "  SELECT a.owner_admin_id FROM attempts a "
                f"  WHERE a.worker_id={table}.worker_id "
                "  AND a.owner_admin_id IS NOT NULL AND a.owner_admin_id<>0 "
                "  ORDER BY a.created_at DESC LIMIT 1"
                ") WHERE owner_admin_id IS NULL OR owner_admin_id=0"
            )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_attempts_owner_admin_id "
            "ON attempts(owner_admin_id)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_worker_events_owner_admin_id "
            "ON worker_events(owner_admin_id)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_operation_events_owner_admin_id "
            "ON operation_events(owner_admin_id)"
        )
        # 任意 job 级 Worker 输出都发生在 executor.start 成功之后，是黑盒已经
        # 启动的可靠证据。高并发时 job_started/合成启动行可能被事件窗口挤掉，
        # 因此用最早输出纠正晚到或由结果时间兜底出来的 started_at。
        self.conn.execute(
            "UPDATE attempts SET started_at=("
            "  SELECT MIN(l.ts) FROM worker_logs l "
            "  WHERE l.job_id=attempts.job_id"
            ") WHERE EXISTS ("
            "  SELECT 1 FROM worker_logs l "
            "  WHERE l.job_id=attempts.job_id"
            ") AND (started_at IS NULL OR started_at>("
            "  SELECT MIN(l.ts) FROM worker_logs l WHERE l.job_id=attempts.job_id"
            "))"
        )
        self.conn.commit()

    # ── 写入 ──

    @_serialized
    def record_attempt(self, job: Job) -> bool:
        try:
            acc = job.account or {}
            account_id = acc.get("account_id", "")
            account_label = acc.get("username") or account_id
            buyer_names = json.dumps([b.get("name", "") for b in job.buyers], ensure_ascii=False)
            demand_key = booking_demand_key({
                "owner_admin_id": acc.get("owner_admin_id"), "project_id": job.project_id,
                "screen_id": job.screen_id, "sku_id": job.sku_id, "deadline": job.deadline,
                "count": job.count,
            }, job.buyers)
            self.conn.execute(
                "INSERT INTO attempts "
                "(job_id,task_id,worker_id,program,buyer_ids,created_at,"
                " project_id,project_name,screen_id,sku_id,ticket_count,screen_name,sku_desc,"
                " pay_money,account_id,account_label,owner_admin_id,buyer_names,deadline,demand_key) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(job_id) DO UPDATE SET "
                "task_id=excluded.task_id,worker_id=excluded.worker_id,"
                "program=excluded.program,buyer_ids=excluded.buyer_ids,"
                "created_at=excluded.created_at,project_id=excluded.project_id,"
                "project_name=excluded.project_name,"
                "screen_id=excluded.screen_id,sku_id=excluded.sku_id,"
                "ticket_count=excluded.ticket_count,"
                "screen_name=excluded.screen_name,sku_desc=excluded.sku_desc,"
                "pay_money=excluded.pay_money,account_id=excluded.account_id,"
                "account_label=excluded.account_label,owner_admin_id=excluded.owner_admin_id,"
                "buyer_names=excluded.buyer_names,"
                "deadline=excluded.deadline,demand_key=CASE WHEN excluded.demand_key<>'' "
                "THEN excluded.demand_key ELSE attempts.demand_key END",
                (job.job_id, job.task_id, job.worker_id, job.program,
                 json.dumps(job.buyer_ids), job.created_at,
                 job.project_id, job.project_name, job.screen_id, job.sku_id,
                 job.count,
                 job.screen_name, job.sku_desc,
                 job.pay_money, account_id, account_label,
                 int(acc.get("owner_admin_id") or 0), buyer_names, job.deadline, demand_key))
            # 远程 Worker 可能比 API 落 attempt 更早发回执行输出；最早输出即为
            # 黑盒已经启动的可靠证据，也可纠正晚到的 job_started。
            self.conn.execute(
                "UPDATE attempts SET started_at=("
                "  SELECT MIN(l.ts) FROM worker_logs l "
                "  WHERE l.job_id=attempts.job_id"
                ") WHERE job_id=? AND EXISTS ("
                "  SELECT 1 FROM worker_logs l WHERE l.job_id=attempts.job_id"
                ") AND (started_at IS NULL OR started_at>("
                "  SELECT MIN(l.ts) FROM worker_logs l WHERE l.job_id=attempts.job_id"
                "))",
                (job.job_id,),
            )
            self.conn.commit()
            log.info("record_attempt: job=%s task=%s account=%s screen=%s sku=%s buyers=%s",
                     job.job_id, job.task_id, account_id,
                     job.screen_name or "(无)", job.sku_desc or "(无)",
                     buyer_names)
            return True
        except Exception as e:  # noqa: BLE001
            self.conn.rollback()
            log.warning("record_attempt 失败: %s", e)
            return False

    @_serialized
    def record_applications(self, applications: list[dict]) -> list[bool]:
        """持久化申请事实；状态更新与删除不能抹掉“曾提交过”这件事。"""
        if not applications:
            return []
        try:
            from .config import _parse_time

            rows = []
            for application in applications:
                assign_body = application.get("assign_body") or {}
                task_id = str(application.get("task_id") or "").strip()
                if not task_id:
                    raise ValueError("申请缺少 task_id")
                source = (
                    "admin_manual"
                    if application.get("source") == "admin_manual"
                    else "public_user"
                )
                buyer_snapshot = application.get("buyer_snapshot") or []
                buyer_names = json.dumps([
                    str(buyer.get("name") or "")
                    for buyer in buyer_snapshot
                    if isinstance(buyer, dict) and buyer.get("name")
                ], ensure_ascii=False)
                deadline_raw = application.get("deadline") or assign_body.get("deadline")
                try:
                    deadline = float(_parse_time(deadline_raw)) if deadline_raw else 0.0
                except (TypeError, ValueError):
                    deadline = 0.0
                rows.append((
                    task_id,
                    source,
                    str(application.get("label") or assign_body.get("label") or ""),
                    float(application.get("created_at") or time.time()),
                    float(application.get("updated_at") or application.get("created_at") or time.time()),
                    int(application.get("project_id") or assign_body.get("project_id") or 0),
                    str(application.get("project_name") or assign_body.get("project_name") or ""),
                    deadline,
                    int(application.get("screen_id") or assign_body.get("screen_id") or 0),
                    int(application.get("sku_id") or assign_body.get("sku_id") or 0),
                    int(application.get("count") or assign_body.get("count") or 1),
                    str(application.get("screen_name") or assign_body.get("screen_name") or ""),
                    str(application.get("sku_desc") or assign_body.get("sku_desc") or ""),
                    int(application.get("pay_money") or assign_body.get("pay_money") or 0),
                    str(application.get("account_id") or assign_body.get("account_id") or ""),
                    str(application.get("username") or application.get("account_label") or application.get("account_id") or ""),
                    int(application.get("owner_admin_id") or 0),
                    buyer_names,
                    str(application.get("status") or "submitted"),
                    str(application.get("job_id") or ""),
                    str(application.get("worker_id") or ""),
                    str(application.get("xianyu_order_id") or assign_body.get("xianyu_order_id") or ""),
                    booking_demand_key(application),
                ))
            self.conn.executemany(
                "INSERT INTO audit_applications "
                "(task_id,source,label,created_at,updated_at,project_id,project_name,deadline,"
                " screen_id,sku_id,ticket_count,screen_name,sku_desc,pay_money,account_id,"
                " account_label,owner_admin_id,buyer_names,status,job_id,worker_id,xianyu_order_id,demand_key) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(task_id) DO UPDATE SET "
                "source=excluded.source,label=excluded.label,updated_at=excluded.updated_at,"
                "project_id=excluded.project_id,project_name=excluded.project_name,"
                "deadline=excluded.deadline,screen_id=excluded.screen_id,sku_id=excluded.sku_id,"
                "ticket_count=excluded.ticket_count,screen_name=excluded.screen_name,"
                "sku_desc=excluded.sku_desc,pay_money=excluded.pay_money,"
                "account_id=excluded.account_id,account_label=excluded.account_label,"
                "owner_admin_id=excluded.owner_admin_id,buyer_names=excluded.buyer_names,"
                "status=excluded.status,"
                "demand_key=CASE WHEN excluded.demand_key<>'' THEN excluded.demand_key "
                "WHEN audit_applications.owner_admin_id=excluded.owner_admin_id "
                "AND audit_applications.project_id=excluded.project_id "
                "AND audit_applications.screen_id=excluded.screen_id "
                "AND audit_applications.sku_id=excluded.sku_id "
                "AND audit_applications.ticket_count=excluded.ticket_count "
                "AND audit_applications.deadline=excluded.deadline "
                "THEN audit_applications.demand_key ELSE '' END,"
                "job_id=CASE WHEN excluded.job_id<>'' THEN excluded.job_id ELSE audit_applications.job_id END,"
                "worker_id=CASE WHEN excluded.worker_id<>'' THEN excluded.worker_id ELSE audit_applications.worker_id END,"
                "xianyu_order_id=CASE WHEN excluded.xianyu_order_id<>'' THEN excluded.xianyu_order_id ELSE audit_applications.xianyu_order_id END",
                rows,
            )
            self.conn.commit()
            return [True] * len(rows)
        except Exception as e:  # noqa: BLE001
            self.conn.rollback()
            log.warning("record_applications 失败: %s", e)
            return [False] * len(applications)

    def record_application(self, application: dict) -> bool:
        return self.record_applications([application])[0]

    @_serialized
    def backfill_attempt_owners(
        self,
        job_owners: dict[str, int],
        account_owners: dict[str, int],
        default_owner_id: int,
    ) -> int:
        """为升级前没有归属字段的实例补齐管理员，优先任务、其次账号。"""
        rows = self.conn.execute(
            "SELECT job_id, account_id FROM attempts "
            "WHERE owner_admin_id IS NULL OR owner_admin_id=0"
        ).fetchall()
        changed = 0
        for job_id, account_id in rows:
            owner_id = int(
                job_owners.get(str(job_id or ""))
                or account_owners.get(str(account_id or ""))
                or default_owner_id
            )
            changed += self.conn.execute(
                "UPDATE attempts SET owner_admin_id=? WHERE job_id=?",
                (owner_id, job_id),
            ).rowcount
        self.conn.commit()
        return changed

    @_serialized
    def reassign_attempt_owner(self, account_id: str, owner_admin_id: int) -> int:
        """客户归属变更后同步未完成及历史实例上下文，保证后续推送给新管理员。"""
        cursor = self.conn.execute(
            "UPDATE attempts SET owner_admin_id=? WHERE account_id=?",
            (int(owner_admin_id), str(account_id or "")),
        )
        self.conn.commit()
        return int(cursor.rowcount)

    @_serialized
    def record_result(self, result: AttemptResult) -> bool:
        try:
            self.conn.execute(
                "INSERT OR REPLACE INTO results "
                "(job_id,task_id,worker_id,success,order_id,reason,detail,buyers_secured,"
                " order_created_at,ts) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (result.job_id, result.task_id, result.worker_id,
                 int(result.success), result.order_id, result.reason, result.detail,
                 json.dumps(result.buyers_secured),
                 float(result.order_created_at or 0), result.ts))
            # 成功结果只能由已启动的抢票进程产生；即使 Redis 的 job_started
            # 事件被高频日志挤出窗口，也不能因此把成功订单排除在审计之外。
            if result.success:
                self.conn.execute(
                    "UPDATE attempts SET started_at=COALESCE(started_at, ?) "
                    "WHERE job_id=?",
                    (float(result.ts or time.time()), result.job_id),
                )
            self.conn.commit()
            return True
        except Exception as e:  # noqa: BLE001
            self.conn.rollback()
            log.warning("record_result 失败: %s", e)
            return False

    @_serialized
    def backfill_manual_termination_results(
        self,
        since_ts: float | None = None,
    ) -> int:
        """用已持久化的停机/释放操作补齐缺失的人工终止结果。

        Biliticket 未成功时会持续重试，因此库存不足、请求过快等原始输出
        都不是终态。这里只接受管理员停止实例或释放实例两种持久化操作作为
        终态证据，并用操作发生时间落库；没有终止操作的执行保持进行中。
        """
        cutoff = self.audit_cutoff() if since_ts is None else float(since_ts)
        rows = self.conn.execute(
            "SELECT a.job_id,a.task_id,a.worker_id,o.action,o.detail,o.ts "
            "FROM attempts a "
            "JOIN operation_events o ON o.id=("
            "  SELECT o2.id FROM operation_events o2 "
            "  WHERE o2.worker_id=a.worker_id "
            "    AND o2.action IN ('cloud_instance_stop_requested',"
            "                      'cloud_instance_release_requested') "
            "    AND o2.ts>=COALESCE(a.started_at,a.created_at,0) "
            "    AND o2.ts<COALESCE(("
            "      SELECT MIN(next_attempt.created_at) FROM attempts next_attempt "
            "      WHERE next_attempt.worker_id=a.worker_id "
            "        AND next_attempt.created_at>a.created_at"
            "    ),1e30) "
            "  ORDER BY o2.ts ASC,o2.id ASC LIMIT 1"
            ") "
            "LEFT JOIN results r ON r.job_id=a.job_id "
            "WHERE a.started_at IS NOT NULL AND r.job_id IS NULL "
            "AND (a.created_at>? OR a.started_at>? OR o.ts>?) "
            "ORDER BY o.ts ASC",
            (cutoff, cutoff, cutoff),
        ).fetchall()
        if not rows:
            return 0
        inserted = 0
        try:
            for job_id, task_id, worker_id, action, detail, ts in rows:
                reason = (
                    "manual_instance_stop"
                    if action == "cloud_instance_stop_requested"
                    else "manual_cloud_release"
                )
                cursor = self.conn.execute(
                    "INSERT OR IGNORE INTO results "
                    "(job_id,task_id,worker_id,success,order_id,reason,detail,"
                    " buyers_secured,order_created_at,ts) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        job_id, task_id, worker_id, 0, "", reason,
                        str(detail or ""), "[]", 0.0, float(ts or 0),
                    ),
                )
                inserted += int(cursor.rowcount)
            self.conn.commit()
            return inserted
        except Exception as exc:  # noqa: BLE001
            self.conn.rollback()
            log.warning("人工终止结果补记失败: %s", exc)
            raise

    @_serialized
    def mark_attempt_started(self, job_id: str, started_at: float | None = None) -> bool:
        """标记抢票黑盒已实际创建；同一 job 只记一次。"""
        if not job_id:
            return False
        cur = self.conn.execute(
            "UPDATE attempts SET started_at=COALESCE(started_at, ?) WHERE job_id=?",
            (float(started_at or time.time()), job_id),
        )
        self.conn.commit()
        return bool(cur.rowcount)

    @_serialized
    def mark_attempt_output_complete(
        self,
        job_id: str,
        completed_at: float | None = None,
    ) -> bool:
        """标记 Worker 已发布该 job 的最后一批原始 stdout。"""
        if not job_id:
            return False
        cur = self.conn.execute(
            "UPDATE attempts SET output_completed_at=COALESCE(output_completed_at, ?) "
            "WHERE job_id=?",
            (float(completed_at or time.time()), job_id),
        )
        self.conn.commit()
        return bool(cur.rowcount)

    @_serialized
    def is_attempt_started(self, job_id: str) -> bool:
        row = self.conn.execute(
            "SELECT started_at FROM attempts WHERE job_id=? LIMIT 1",
            (job_id,),
        ).fetchone()
        return bool(row and row[0])

    @_serialized
    def record_worker_event(self, worker_id: str, event: str, detail: str = "",
                            owner_admin_id: int = 0) -> bool:
        try:
            owner_id = int(owner_admin_id or self._owner_for_worker(worker_id) or 0)
            self.conn.execute(
                "INSERT INTO worker_events "
                "(worker_id,event,detail,owner_admin_id,ts) VALUES (?,?,?,?,?)",
                (worker_id, event, detail, owner_id, time.time()))
            self.conn.commit()
            return True
        except Exception as e:  # noqa: BLE001
            self.conn.rollback()
            log.warning("record_worker_event 失败: %s", e)
            return False

    @_serialized
    def list_follow_targets(self, owner_admin_id: int) -> list[dict]:
        rows = self.conn.execute(
            "SELECT uid,username FROM bilibili_follow_targets WHERE owner_admin_id=? ORDER BY uid",
            (owner_admin_id,),
        ).fetchall()
        return [{"uid": row[0], "username": row[1]} for row in rows]

    @_serialized
    def save_follow_target(self, owner_admin_id: int, uid: str, username: str) -> dict:
        self.conn.execute(
            "INSERT INTO bilibili_follow_targets(owner_admin_id,uid,username) VALUES(?,?,?) "
            "ON CONFLICT(owner_admin_id,uid) DO UPDATE SET username=excluded.username",
            (owner_admin_id, uid, username),
        )
        self.conn.commit()
        return {"uid": uid, "username": username}

    @_serialized
    def delete_follow_target(self, owner_admin_id: int, uid: str) -> None:
        self.conn.execute(
            "DELETE FROM bilibili_follow_targets WHERE owner_admin_id=? AND uid=?",
            (owner_admin_id, uid),
        )
        self.conn.commit()

    @_serialized
    def record_operation(self, action: str, label: str = "", task_id: str = "",
                         worker_id: str = "", detail: str = "", ts: float | None = None,
                         owner_admin_id: int = 0) -> bool:
        return self.record_operations([{
            "action": action,
            "label": label,
            "task_id": task_id,
            "worker_id": worker_id,
            "detail": detail,
            "ts": ts,
            "owner_admin_id": owner_admin_id,
        }])[0]

    @_serialized
    def record_operations(self, records: list[dict]) -> list[bool]:
        """在同一事务中记录一批审计事件，降低突发提交的锁与 fsync 次数。"""
        if not records:
            return []
        try:
            rows = []
            for record in records:
                worker_id = str(record.get("worker_id") or "")
                owner_id = int(
                    record.get("owner_admin_id")
                    or self._owner_for_worker(worker_id)
                    or 0
                )
                rows.append((
                    str(record.get("action") or ""),
                    str(record.get("label") or ""),
                    str(record.get("task_id") or ""),
                    worker_id,
                    str(record.get("detail") or ""),
                    owner_id,
                    record.get("ts") or time.time(),
                ))
            self.conn.executemany(
                "INSERT INTO operation_events "
                "(action,label,task_id,worker_id,detail,owner_admin_id,ts) "
                "VALUES (?,?,?,?,?,?,?)",
                rows,
            )
            self.conn.commit()
            return [True] * len(records)
        except Exception as e:  # noqa: BLE001
            self.conn.rollback()
            log.warning("record_operation 失败: %s", e)
            return [False] * len(records)

    def _owner_for_worker(self, worker_id: str) -> int:
        """从持久化 attempt 推断历史 Worker 的归属，不依赖当前实例快照。"""
        if not worker_id:
            return 0
        row = self.conn.execute(
            "SELECT owner_admin_id FROM attempts WHERE worker_id=? "
            "AND owner_admin_id IS NOT NULL AND owner_admin_id<>0 "
            "ORDER BY created_at DESC LIMIT 1",
            (worker_id,),
        ).fetchone()
        return int(row[0] or 0) if row else 0

    @_serialized
    def record_worker_log(self, worker_id: str, job_id: str = "", task_id: str = "",
                          line: str = "", ts: float | None = None) -> bool:
        return self.record_worker_logs(
            worker_id,
            job_id=job_id,
            task_id=task_id,
            lines=[line],
            ts=ts,
        )

    @_serialized
    def record_worker_logs(self, worker_id: str, job_id: str = "", task_id: str = "",
                           lines: Iterable[object] = (),
                           ts: float | None = None,
                           source_event_uid: str | None = None) -> bool:
        return self.record_worker_log_events([{
            "worker_id": worker_id, "job_id": job_id, "task_id": task_id,
            "lines": lines, "ts": ts, "event_uid": source_event_uid,
        }])

    @_serialized
    def record_worker_log_events(self, events: Iterable[dict]) -> bool:
        inserts = []
        start_times: dict[str, float] = {}
        for event in events:
            worker_id = event.get("worker_id") or ""
            lines = event.get("lines") or []
            times = event.get("line_ts") or []
            if not worker_id or not lines:
                continue
            job_id = event.get("job_id") or ""
            task_id = event.get("task_id") or ""
            logged_at = float(event.get("ts") or time.time())
            source_event_uid = event.get("event_uid")
            inserts.extend(
                (worker_id, job_id, task_id, str(line),
                 times[index] if index < len(times) else logged_at, source_event_uid, index)
                for index, line in enumerate(lines) if line != ""
            )
            if job_id:
                start_times[job_id] = min(start_times.get(job_id, logged_at), logged_at)
        if not inserts:
            return True
        try:
            self.conn.executemany(
                "INSERT OR IGNORE INTO worker_logs "
                "(worker_id,job_id,task_id,line,ts,source_event_uid,source_line_index) "
                "VALUES (?,?,?,?,?,?,?)",
                inserts,
            )
            if start_times:
                self.conn.executemany(
                    "UPDATE attempts SET started_at=CASE "
                    "WHEN started_at IS NULL OR started_at>? THEN ? ELSE started_at END "
                    "WHERE job_id=?",
                    [(logged_at, logged_at, job_id) for job_id, logged_at in sorted(start_times.items())],
                )
            self.conn.commit()
            return True
        except Exception as e:  # noqa: BLE001
            try:
                self.conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            log.warning("record_worker_logs 失败: %s", e)
            return False

    # ── 查询 ──

    @_serialized
    def get_attempt(self, job_id: str) -> Optional[dict]:
        """按 job_id 取指派时落库的配置简述（活动/场次/票档/账号/购票人），供购票后推送富化消息。"""
        cur = self.conn.execute(
            "SELECT task_id,worker_id,program,buyer_ids,created_at,deadline,"
            "project_id,screen_id,sku_id,screen_name,sku_desc,pay_money,"
            "account_id,account_label,owner_admin_id,buyer_names,ticket_count,"
            "output_completed_at "
            "FROM attempts WHERE job_id=? LIMIT 1",
            (job_id,))
        row = cur.fetchone()
        if not row:
            return None
        cols = (
            "task_id", "worker_id", "program", "buyer_ids", "created_at", "deadline",
            "project_id", "screen_id", "sku_id", "screen_name", "sku_desc",
            "pay_money", "account_id", "account_label", "owner_admin_id", "buyer_names",
            "ticket_count", "output_completed_at",
        )
        d = dict(zip(cols, row))
        for field in ("buyer_ids", "buyer_names"):
            if d.get(field):
                try:
                    d[field] = json.loads(d[field])
                except Exception:  # noqa: BLE001
                    d[field] = []
            else:
                d[field] = []
        return d

    @_serialized
    def get_audit_attempts(
        self,
        owner_admin_id: int | None = None,
        limit: int | None = None,
        owner_admin_ids: list[int] | tuple[int, ...] | None = None,
    ) -> list[dict]:
        """返回清空点之后的真实抢票生命周期，供审计页按活动批次聚合。

        与 ``get_recent_audit_results`` 不同，这里保留尚未启动、进行中和所有
        已结束的任务。前端因此可以基于持久化事实展示“总申请 → 已启动 →
        已结束执行 → 抢票成功”，未成功的终态统一解释为人工终止。
        """
        cutoff = self.audit_cutoff()
        owner_clause = ""
        params: list[object] = [cutoff, cutoff, cutoff]
        if owner_admin_id is not None:
            owner_clause = "AND a.owner_admin_id=? "
            params.append(int(owner_admin_id))
        elif owner_admin_ids:
            normalized_owner_ids = tuple(sorted({int(value) for value in owner_admin_ids}))
            owner_clause = "AND a.owner_admin_id IN (" + ",".join(
                "?" for _value in normalized_owner_ids
            ) + ") "
            params.extend(normalized_owner_ids)
        limit_clause = ""
        if limit is not None:
            limit_clause = " LIMIT ?"
            params.append(max(1, int(limit)))
        cur = self.conn.execute(
            "SELECT a.job_id,a.task_id,a.worker_id,a.program,a.created_at,a.started_at,"
            "       a.project_id,a.project_name,a.screen_id,a.sku_id,a.ticket_count,"
            "       a.screen_name,a.sku_desc,a.pay_money,a.account_id,a.account_label,"
            "       a.owner_admin_id,a.buyer_ids,a.buyer_names,a.deadline,"
            "       r.job_id,r.success,r.order_id,r.reason,r.detail,r.buyers_secured,"
            "       r.order_created_at,r.ts,"
            "       osh.status,osh.refund_status,osh.status_text,osh.state,osh.ctime,osh.refreshed_at,a.demand_key "
            "FROM attempts a LEFT JOIN results r ON r.job_id=a.job_id "
            "LEFT JOIN order_status_history osh "
            "ON osh.account_id=a.account_id AND osh.order_id=r.order_id "
            "WHERE (a.created_at>? OR COALESCE(a.started_at,0)>? OR COALESCE(r.ts,0)>?) "
            + owner_clause +
            "ORDER BY MAX(COALESCE(r.ts,0),COALESCE(a.started_at,0),COALESCE(a.created_at,0)) DESC"
            + limit_clause,
            tuple(params),
        )
        cols = (
            "job_id", "attempt_task_id", "worker_id", "program", "created_at", "started_at",
            "project_id", "project_name", "screen_id", "sku_id", "ticket_count",
            "screen_name", "sku_desc", "pay_money", "account_id", "account_label",
            "owner_admin_id", "buyer_ids", "buyer_names", "deadline",
            "result_job_id", "result_success", "order_id", "reason", "detail",
            "buyers_secured", "order_created_at", "result_ts",
            "platform_status", "platform_refund_status", "platform_status_text", "platform_status_state",
            "platform_status_ctime", "platform_status_refreshed_at",
            "demand_key",
        )
        output = []
        for row in cur.fetchall():
            item = dict(zip(cols, row))
            for field in ("buyer_ids", "buyer_names", "buyers_secured"):
                try:
                    item[field] = json.loads(item.get(field) or "[]")
                except (TypeError, ValueError):
                    item[field] = []
            item["result_recorded"] = bool(item.pop("result_job_id", ""))
            if item["result_recorded"]:
                item["result_success"] = bool(item.get("result_success"))
            else:
                item["result_success"] = None
            declared_count = int(item.get("ticket_count") or 0)
            item["ticket_count"] = declared_count or max(
                len(item.get("buyer_names") or []),
                len(item.get("buyers_secured") or []),
                len(item.get("buyer_ids") or []),
                1,
            )
            output.append(item)
        return _enrich_project_names(output)

    @_serialized
    def get_revenue_success_rows(self, owner_ids=None) -> list[dict]:
        """读取收益所需的成功结果，保留同一申请重新派发前的成功记录。"""
        if owner_ids is not None and not owner_ids:
            return []
        cutoff = self.audit_cutoff()
        params = [cutoff, cutoff, cutoff]
        owner_clause = ""
        if owner_ids is not None:
            owner_clause = " AND a.owner_admin_id IN (" + ",".join("?" for _ in owner_ids) + ")"
            params.extend(owner_ids)
        cursor = self.conn.execute(
            """
            WITH applications_by_job AS (
                SELECT task_id, job_id, owner_admin_id,
                       ROW_NUMBER() OVER (PARTITION BY job_id,owner_admin_id
                                          ORDER BY created_at DESC,task_id DESC) AS rank
                FROM audit_applications WHERE job_id<>'' AND created_at>?
            ), applications_by_worker AS (
                SELECT task_id, worker_id, owner_admin_id, project_id, account_id,
                       ROW_NUMBER() OVER (PARTITION BY worker_id,owner_admin_id,project_id,account_id
                                          ORDER BY created_at DESC,task_id DESC) AS rank
                FROM audit_applications WHERE worker_id<>'' AND created_at>?
            )
            SELECT a.job_id, COALESCE(NULLIF(p.project_id,0),a.project_id),
                   COALESCE(NULLIF(p.project_name,''),a.project_name),
                   a.owner_admin_id, COALESCE(NULLIF(p.deadline,0),a.deadline),
                   a.created_at, COALESCE(NULLIF(a.started_at,0),NULLIF(r.ts,0),a.created_at),
                   COALESCE(NULLIF(p.screen_name,''),a.screen_name),
                   COALESCE(NULLIF(p.sku_desc,''),a.sku_desc),
                   COALESCE(NULLIF(p.ticket_count,0),a.ticket_count), r.order_id,
                   r.buyers_secured, r.order_created_at, r.ts, p.xianyu_order_id, p.task_id
            FROM results r JOIN attempts a ON a.job_id=r.job_id
            LEFT JOIN applications_by_job j
                ON j.job_id=a.job_id AND j.owner_admin_id=a.owner_admin_id AND j.rank=1
            LEFT JOIN applications_by_worker w
                ON j.task_id IS NULL AND w.worker_id=a.worker_id AND w.owner_admin_id=a.owner_admin_id
                   AND w.project_id=a.project_id AND w.account_id=a.account_id AND w.rank=1
            LEFT JOIN audit_applications p ON p.task_id=COALESCE(j.task_id,w.task_id)
            WHERE r.success=1 AND TRIM(COALESCE(r.order_id,''))<>''
              AND (a.created_at>? OR COALESCE(a.started_at,0)>? OR COALESCE(r.ts,0)>?)
            """ + owner_clause + " ORDER BY a.job_id",
            (cutoff, cutoff, *params),
        )
        fields = (
            "job_id", "project_id", "project_name", "owner_admin_id", "deadline",
            "created_at", "started_at", "screen_name", "sku_desc", "ticket_count",
            "order_id", "buyers_secured", "order_created_at", "result_ts",
            "xianyu_order_id", "application_task_id",
        )
        output = []
        for values in cursor.fetchall():
            row = dict(zip(fields, values))
            try:
                row["buyers_secured"] = json.loads(row["buyers_secured"] or "[]")
            except (TypeError, ValueError):
                row["buyers_secured"] = []
            row.update(result_recorded=True, result_success=True)
            output.append(row)
        # 无成功结果的活动及开抢批次也需要出现在收益分类中。
        catalog = self.conn.execute(
            "SELECT a.project_id, a.project_name, a.owner_admin_id, a.deadline, MAX(a.created_at) "
            "FROM audit_applications a WHERE a.created_at>?" + owner_clause
            + " GROUP BY a.project_id,a.project_name,a.owner_admin_id,a.deadline",
            (cutoff, *params[3:]),
        )
        for project_id, title, owner_id, deadline, created_at in catalog.fetchall():
            key = json.dumps([project_id, title, owner_id, deadline], ensure_ascii=False)
            output.append({
                "job_id": f"revenue-catalog:{key}", "project_id": project_id,
                "project_name": title, "owner_admin_id": owner_id,
                "deadline": deadline, "created_at": created_at, "ticket_count": 1,
            })
        return _enrich_project_names(output)

    @_serialized
    def get_archived_success_cards(self, owner_ids, runtime_ids, limit: int = 2000) -> list[dict]:
        """仅读取已经离开运行表的成功申请，供管理端卡片展示。"""
        params = [self.audit_cutoff()]
        where = ["a.created_at>?", "a.status='success'"]
        if owner_ids is not None:
            if not owner_ids:
                return []
            owners = sorted(owner_ids)
            where.append("a.owner_admin_id IN (" + ",".join("?" for _ in owners) + ")")
            params.extend(owners)
        if runtime_ids:
            ids = sorted(runtime_ids)
            where.append("a.task_id NOT IN (" + ",".join("?" for _ in ids) + ")")
            params.extend(ids)
        fields = ("task_id", "project_id", "project_name", "label", "deadline", "screen_id",
                  "screen_name", "sku_desc", "ticket_count", "account_id", "username", "owner_admin_id",
                  "buyer_names", "xianyu_order_id", "created_at", "program")
        rows = self.conn.execute(
            "SELECT a.task_id,a.project_id,COALESCE(NULLIF(TRIM(a.project_name),''),NULLIF(TRIM(t.project_name),''),''),"
            "a.label,a.deadline,a.screen_id,a.screen_name,"
            "a.sku_desc,a.ticket_count,a.account_id,a.account_label,a.owner_admin_id,a.buyer_names,"
            "a.xianyu_order_id,a.created_at,COALESCE(t.program,'') "
            "FROM audit_applications a LEFT JOIN attempts t ON t.job_id=a.job_id "
            "AND t.owner_admin_id=a.owner_admin_id WHERE " + " AND ".join(where) +
            " ORDER BY a.created_at DESC,a.task_id DESC LIMIT ?", (*params, max(1, min(limit, 2000))),
        ).fetchall()
        result = []
        for row in rows:
            item = dict(zip(fields, row))
            try:
                names = json.loads(item.pop("buyer_names") or "[]")
            except (TypeError, ValueError):
                names = []
            item["buyer_snapshot"] = [{"name": name} for name in names if isinstance(name, str) and name] if isinstance(names, list) else []
            item["status"] = "success"
            item["archive_only"] = True
            result.append(item)
        # 早期成功申请经常只有简称。同一项目其他归档记录若已有正式名称，优先用于恢复。
        known = {int(item["project_id"]) for item in result if item.get("project_id") and item.get("project_name")}
        missing = sorted({int(item["project_id"]) for item in result if item.get("project_id")} - known)
        title_rows = []
        if missing:
            title_params = [self.audit_cutoff(), *missing]
            clauses = ["created_at>?", "project_id IN (" + ",".join("?" for _ in missing) + ")",
                       "NULLIF(TRIM(project_name),'') IS NOT NULL"]
            if owner_ids is not None:
                clauses.append("owner_admin_id IN (" + ",".join("?" for _ in owners) + ")")
                title_params.extend(owners)
            titles = self.conn.execute(
                "SELECT DISTINCT project_id, project_name FROM audit_applications WHERE " + " AND ".join(clauses),
                tuple(title_params),
            ).fetchall()
            title_rows = [{"project_id": project_id, "project_name": title} for project_id, title in titles]
        enriched = _enrich_project_names([*result, *title_rows])[:len(result)]
        for item in enriched:
            if not item.get("project_name"):
                item["project_name"] = f"项目 {item['project_id']}" if item.get("project_id") else "未归属活动"
        return enriched

    @_serialized
    def get_audit_applications(
        self,
        owner_admin_id: int | None = None,
        limit: int | None = None,
        owner_admin_ids: list[int] | tuple[int, ...] | None = None,
    ) -> list[dict]:
        """返回清空点后的全部申请，包含未审核、被拒绝和未分配申请。"""
        cutoff = self.audit_cutoff()
        owner_clause = ""
        params: list[object] = [cutoff]
        if owner_admin_id is not None:
            owner_clause = " AND owner_admin_id=?"
            params.append(int(owner_admin_id))
        elif owner_admin_ids:
            normalized_owner_ids = tuple(sorted({int(value) for value in owner_admin_ids}))
            owner_clause = " AND owner_admin_id IN (" + ",".join(
                "?" for _value in normalized_owner_ids
            ) + ")"
            params.extend(normalized_owner_ids)
        limit_clause = ""
        if limit is not None:
            limit_clause = " LIMIT ?"
            params.append(max(1, int(limit)))
        cur = self.conn.execute(
            "SELECT task_id,source,label,created_at,updated_at,project_id,project_name,deadline,"
            "screen_id,sku_id,ticket_count,screen_name,sku_desc,pay_money,account_id,"
            "account_label,owner_admin_id,buyer_names,status,job_id,worker_id,xianyu_order_id,demand_key "
            "FROM audit_applications WHERE created_at>?" + owner_clause +
            " ORDER BY created_at DESC" + limit_clause,
            tuple(params),
        )
        cols = (
            "application_task_id", "application_source", "attempt_task_id", "application_created_at",
            "application_updated_at", "project_id", "project_name", "deadline",
            "screen_id", "sku_id", "ticket_count", "screen_name", "sku_desc",
            "pay_money", "account_id", "account_label", "owner_admin_id",
            "buyer_names", "application_status", "job_id", "application_worker_id",
            "xianyu_order_id",
            "demand_key",
        )
        output = []
        for row in cur.fetchall():
            item = dict(zip(cols, row))
            try:
                item["buyer_names"] = json.loads(item.get("buyer_names") or "[]")
            except (TypeError, ValueError):
                item["buyer_names"] = []
            submitted_deadline = float(item.get("deadline") or 0)
            item["submitted_deadline"] = submitted_deadline
            item["deadline_corrected"] = False
            output.append(item)
        return _enrich_project_names(output)

    @_serialized
    def get_refund_applications(self, order_ids: list[str]) -> list[dict]:
        fields = ("xianyu_order_id", "task_id", "owner_admin_id", "status", "project_name", "sale_at",
                  "job_id", "started_at", "result_success", "order_id", "result_at", "buyers_secured")
        output = []
        for start in range(0, len(order_ids), 300):
            batch = order_ids[start:start + 300]
            placeholders = ",".join("?" for _ in batch)
            rows = self.conn.execute(
                "SELECT app.xianyu_order_id,app.task_id,app.owner_admin_id,app.status,app.project_name,app.deadline,"
                "COALESCE(a.job_id,app.job_id),a.started_at,r.success,r.order_id,r.ts,r.buyers_secured "
                "FROM audit_applications app LEFT JOIN attempts a "
                "ON a.owner_admin_id=app.owner_admin_id AND (a.job_id=app.job_id OR a.task_id=app.task_id) "
                "LEFT JOIN results r ON r.job_id=COALESCE(a.job_id,app.job_id) "
                f"WHERE TRIM(app.xianyu_order_id) IN ({placeholders})", batch,
            ).fetchall()
            for row in rows:
                record = dict(zip(fields, row))
                record["buyers_secured"] = bool(record["buyers_secured"] not in (None, "", "[]", "null"))
                output.append(record)
        return output

    @_serialized
    def order_output_states(self, job_ids: Iterable[str]) -> dict:
        """仅读取等待收尾的任务所需的完成标记和宽限期依据。"""
        ids = list(dict.fromkeys(job_ids))
        states = {}
        for start in range(0, len(ids), 400):
            batch = ids[start:start + 400]
            marks = ",".join("?" for _ in batch)
            rows = self.conn.execute(
                "SELECT a.job_id, a.output_completed_at, r.success, r.ts "
                "FROM attempts a LEFT JOIN results r ON r.job_id=a.job_id "
                f"WHERE a.job_id IN ({marks})", tuple(batch),
            ).fetchall()
            for job_id, completed_at, success, ts in rows:
                states[job_id] = (bool(completed_at), bool(success), float(ts or 0))
        return states

    @_serialized
    def get_result(self, job_id: str) -> Optional[dict]:
        cur = self.conn.execute(
            "SELECT job_id,task_id,worker_id,success,order_id,reason,detail,"
            "buyers_secured,order_created_at,ts FROM results WHERE job_id=? LIMIT 1",
            (job_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        cols = (
            "job_id", "task_id", "worker_id", "success", "order_id",
            "reason", "detail", "buyers_secured", "order_created_at", "ts",
        )
        result = dict(zip(cols, row))
        try:
            result["buyers_secured"] = json.loads(result.get("buyers_secured") or "[]")
        except (TypeError, ValueError):
            result["buyers_secured"] = []
        return result

    @_serialized
    def get_unresolved_biliticket_results(
        self, since_ts: float, limit: int = 100
    ) -> list[dict]:
        """取近期已成功、但尚未补齐订单号或真实下单时间的 Biliticket 结果。

        Collector 重启后用它恢复订单号核对，避免黑盒成功后释放云主机与
        API 进程重启恰好撞在一起时，永久留下空订单号。
        """
        cur = self.conn.execute(
            "SELECT r.job_id,r.ts "
            "FROM results r JOIN attempts a ON r.job_id=a.job_id "
            "WHERE r.success=1 AND (COALESCE(r.order_id,'')='' "
            "OR COALESCE(r.order_created_at,0)<=0) "
            "AND LOWER(COALESCE(a.program,''))='biliticket' AND r.ts>=? "
            "ORDER BY r.ts DESC LIMIT ?",
            (float(since_ts), int(limit)),
        )
        return [
            {"job_id": str(row[0] or ""), "ts": float(row[1] or 0)}
            for row in cur.fetchall()
        ]

    @_serialized
    def get_recent_results(self, limit: int = 50) -> list[dict]:
        # LEFT JOIN attempts 带出配置简述（活动/场次/票档/账号/购票人名）——
        # 审计前端据此「按活动·场次·票档分类抢到的票」+「最近结果显示配置简述」。
        # LEFT 兜底：老结果可能无对应 attempts 行，这些字段为 None。
        cur = self.conn.execute(
            "SELECT r.job_id,r.task_id,r.worker_id,r.success,r.order_id,r.reason,r.detail,"
            "       r.buyers_secured,r.order_created_at,r.ts,"
            "       a.project_id,a.project_name,a.task_id,a.screen_id,a.sku_id,a.screen_name,a.sku_desc,"
            "       a.pay_money,a.account_label,a.owner_admin_id,a.buyer_names "
            "FROM results r LEFT JOIN attempts a ON r.job_id = a.job_id "
            "ORDER BY r.ts DESC LIMIT ?", (limit,))
        cols = ("job_id", "task_id", "worker_id", "success", "order_id", "reason", "detail",
                "buyers_secured", "order_created_at", "ts", "project_id", "project_name", "attempt_task_id",
                "screen_id", "sku_id",
                "screen_name", "sku_desc", "pay_money",
                "account_label", "owner_admin_id", "buyer_names")
        out = []
        for row in cur.fetchall():
            d = dict(zip(cols, row))
            # buyer_names 落库时是 JSON 字符串，反解为 list 供前端直接用
            if d.get("buyer_names"):
                try:
                    d["buyer_names"] = json.loads(d["buyer_names"])
                except (ValueError, TypeError):
                    d["buyer_names"] = []
            else:
                d["buyer_names"] = []
            out.append(d)
        return _enrich_project_names(out)

    @_serialized
    def get_recent_audit_results(
        self, limit: int | None = 50, owner_admin_id: int | None = None
    ) -> list[dict]:
        """审计页只展示已启动订单的最终业务结果。

        中间失败、暂停、替换等结果仍保留在 results 供任务状态判断，但不进入
        “最近结果”；只有抢票成功和未抢到票后释放云服务器两种结果可见。
        """
        cutoff = self.audit_cutoff()
        owner_clause = ""
        params: list[object] = [cutoff]
        if owner_admin_id is not None:
            owner_clause = "AND a.owner_admin_id=? "
            params.append(int(owner_admin_id))
        limit_clause = ""
        if limit is not None:
            limit_clause = "LIMIT ?"
            params.append(int(limit))
        cur = self.conn.execute(
            "SELECT r.job_id,r.task_id,r.worker_id,r.success,r.order_id,r.reason,r.detail,"
            "       r.buyers_secured,r.order_created_at,r.ts,"
            "       a.project_id,a.project_name,a.task_id,a.screen_id,a.sku_id,a.screen_name,a.sku_desc,"
            "       a.pay_money,a.account_label,a.owner_admin_id,a.buyer_names "
            "FROM results r JOIN attempts a ON r.job_id=a.job_id "
            "WHERE a.started_at IS NOT NULL "
            "AND r.ts>? "
            + owner_clause +
            "AND (r.success=1 OR r.reason='manual_cloud_release') "
            "ORDER BY r.ts DESC " + limit_clause,
            tuple(params),
        )
        cols = (
            "job_id", "task_id", "worker_id", "success", "order_id", "reason",
            "detail", "buyers_secured", "order_created_at", "ts", "project_id", "project_name",
            "attempt_task_id", "screen_id", "sku_id", "screen_name", "sku_desc", "pay_money",
            "account_label", "owner_admin_id", "buyer_names",
        )
        out = []
        for row in cur.fetchall():
            item = dict(zip(cols, row))
            try:
                item["buyer_names"] = json.loads(item.get("buyer_names") or "[]")
            except (TypeError, ValueError):
                item["buyer_names"] = []
            out.append(item)
        return _enrich_project_names(out)

    @_serialized
    def metrics(self, owner_admin_id: int | None = None) -> dict:
        """订单指标：实际启动的黑盒进程数 / 抢票成功数 / 成功率。

        暂停、任务替换、创建失败等控制结果不会改变订单总数，也不进入原因分布。
        """
        try:
            cutoff = self.audit_cutoff()
            owner_clause = ""
            owner_params: tuple[int, ...] = ()
            if owner_admin_id is not None:
                owner_clause = " AND a.owner_admin_id=?"
                owner_params = (int(owner_admin_id),)
            total_orders = int(self.conn.execute(
                "SELECT COUNT(*) FROM attempts a "
                "WHERE a.started_at IS NOT NULL" + owner_clause + " AND (a.started_at>? OR EXISTS ("
                "  SELECT 1 FROM results r WHERE r.job_id=a.job_id AND r.ts>? "
                "  AND (r.success=1 OR r.reason='manual_cloud_release')"
                "))",
                (*owner_params, cutoff, cutoff),
            ).fetchone()[0])
            success_count = int(self.conn.execute(
                "SELECT COUNT(*) FROM results r JOIN attempts a ON r.job_id=a.job_id "
                "WHERE a.started_at IS NOT NULL" + owner_clause + " AND r.success=1 AND r.ts>?",
                (*owner_params, cutoff),
            ).fetchone()[0])
            not_secured_count = int(self.conn.execute(
                "SELECT COUNT(*) FROM results r JOIN attempts a ON r.job_id=a.job_id "
                "WHERE a.started_at IS NOT NULL" + owner_clause + " AND r.success=0 "
                "AND r.reason='manual_cloud_release' AND r.ts>?",
                (*owner_params, cutoff),
            ).fetchone()[0])
        except Exception as e:  # noqa: BLE001
            log.warning("metrics 聚合失败: %s", e)
            return {"total_orders": 0, "total_attempts": 0, "success_count": 0, "success_rate": 0,
                    "reasons": {}}
        reasons = {}
        if success_count:
            reasons["ok"] = success_count
        if not_secured_count:
            reasons["not_secured"] = not_secured_count
        return {
            "total_orders": total_orders,
            # 保留旧字段，避免尚未刷新静态资源的页面读到 undefined。
            "total_attempts": total_orders,
            "success_count": success_count,
            "success_rate": round(success_count / total_orders, 4) if total_orders else 0,
            "reasons": reasons,
        }

    @_serialized
    def get_worker_events(
        self,
        worker_id: Optional[str] = None,
        limit: int = 50,
        owner_admin_id: int | None = None,
    ) -> list[dict]:
        cutoff = self.audit_cutoff()
        owner_clause = ""
        owner_params: tuple[int, ...] = ()
        if owner_admin_id is not None:
            owner_clause = " AND owner_admin_id=?"
            owner_params = (int(owner_admin_id),)
        if worker_id:
            cur = self.conn.execute(
                "SELECT worker_id,event,detail,owner_admin_id,ts FROM worker_events "
                "WHERE worker_id=? AND ts>?" + owner_clause + " ORDER BY ts DESC LIMIT ?",
                (worker_id, cutoff, *owner_params, limit))
        else:
            cur = self.conn.execute(
                "SELECT worker_id,event,detail,owner_admin_id,ts FROM worker_events "
                "WHERE ts>?" + owner_clause + " ORDER BY ts DESC LIMIT ?",
                (cutoff, *owner_params, limit))
        return [dict(zip(("worker_id", "event", "detail", "owner_admin_id", "ts"), row))
                for row in cur.fetchall()]

    @_serialized
    def get_operation_events(
        self, limit: int = 50, owner_admin_id: int | None = None
    ) -> list[dict]:
        cutoff = self.audit_cutoff()
        owner_clause = ""
        owner_params: tuple[int, ...] = ()
        if owner_admin_id is not None:
            owner_clause = " AND owner_admin_id=?"
            owner_params = (int(owner_admin_id),)
        cur = self.conn.execute(
            "SELECT action,label,task_id,worker_id,detail,owner_admin_id,ts FROM operation_events "
            "WHERE ts>?" + owner_clause + " ORDER BY ts DESC LIMIT ?",
            (cutoff, *owner_params, limit))
        return [dict(zip(("action", "label", "task_id", "worker_id", "detail", "owner_admin_id", "ts"), row))
                for row in cur.fetchall()]

    @_serialized
    def record_order_statuses(self, statuses: Iterable[dict]) -> int:
        """持久化平台最后一次成功检测到的订单状态。"""
        rows = []
        for status in statuses:
            account_id = str(status.get("account_id") or "").strip()
            order_id = str(status.get("order_id") or "").strip()
            refreshed_at = float(status.get("refreshed_at") or 0)
            if not account_id or not order_id or refreshed_at <= 0:
                continue
            rows.append((
                account_id,
                order_id,
                int(status.get("status") or 0),
                int(status.get("refund_status") or 0),
                str(status.get("status_text") or ""),
                str(status.get("state") or "unknown"),
                str(status.get("ctime") or ""),
                refreshed_at,
            ))
        if not rows:
            return 0
        self.conn.executemany(
            "INSERT INTO order_status_history "
            "(account_id,order_id,status,refund_status,status_text,state,ctime,refreshed_at) "
            "VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(account_id,order_id) DO UPDATE SET "
            "status=excluded.status,refund_status=excluded.refund_status,status_text=excluded.status_text,"
            "state=excluded.state,ctime=excluded.ctime,refreshed_at=excluded.refreshed_at "
            "WHERE excluded.refreshed_at>=order_status_history.refreshed_at",
            rows,
        )
        # 订单详情是平台原始证据。旧 Collector 只保存了订单号、遗漏下单时间时，
        # 用同账号同订单详情中的 ctime 补齐 results，避免审计页永久“待核对”。
        for account_id, order_id, _status, _refund, _text, _state, ctime, _refreshed in rows:
            normalized_ctime = str(ctime or "").strip().replace("/", "-")
            if not normalized_ctime:
                continue
            try:
                created_at = parse_cst_str(normalized_ctime)
            except (TypeError, ValueError):
                continue
            self.conn.execute(
                "UPDATE results SET order_created_at=? "
                "WHERE order_id=? AND COALESCE(order_created_at,0)<=0 "
                "AND EXISTS (SELECT 1 FROM attempts a "
                "            WHERE a.job_id=results.job_id AND a.account_id=?)",
                (created_at, order_id, account_id),
            )
        self.conn.commit()
        return len(rows)

    @_serialized
    def get_order_statuses(
        self, account_id: str, order_ids: Iterable[str]
    ) -> dict[str, dict]:
        """读取指定账号订单最后一次成功检测到的状态。"""
        values = sorted({str(value or "").strip() for value in order_ids if value})
        if not values:
            return {}
        placeholders = ",".join("?" for _ in values)
        rows = self.conn.execute(
            "SELECT account_id,order_id,status,refund_status,status_text,state,ctime,refreshed_at "
            f"FROM order_status_history WHERE account_id=? AND order_id IN ({placeholders})",
            (str(account_id), *values),
        ).fetchall()
        columns = (
            "account_id", "order_id", "status", "refund_status", "status_text", "state",
            "ctime", "refreshed_at",
        )
        return {
            str(row[1]): {**dict(zip(columns, row)), "found": True}
            for row in rows
        }

    @_serialized
    def worker_log_page(self, worker_id: str, **options) -> dict:
        return read_log_page(self.conn, worker_id=worker_id, **options)

    @_serialized
    def get_worker_logs(self, worker_id: str, limit: int = 300) -> list[dict]:
        cur = self.conn.execute(
            "SELECT worker_id,job_id,task_id,line,ts FROM worker_logs "
            "WHERE worker_id=? ORDER BY id DESC LIMIT ?", (worker_id, limit))
        rows = [dict(zip(("worker_id", "job_id", "task_id", "line", "ts"), row))
                for row in cur.fetchall()]
        rows.reverse()
        return rows

    @_serialized
    def audit_cutoff(self) -> float:
        row = self.conn.execute(
            "SELECT value FROM audit_meta WHERE key='cleared_at' LIMIT 1"
        ).fetchone()
        return float(row[0] or 0) if row else 0.0

    @_serialized
    def clear_audit(self, cleared_at: float | None = None) -> float:
        """清空审计展示，但保留任务状态所依赖的订单与结果真相。"""
        cutoff = float(cleared_at or time.time())
        self.conn.execute(
            "INSERT OR REPLACE INTO audit_meta (key,value) VALUES ('cleared_at',?)",
            (cutoff,),
        )
        self.conn.execute("DELETE FROM worker_events")
        self.conn.execute("DELETE FROM operation_events")
        self.conn.commit()
        return cutoff

    @_serialized
    def close(self):
        self.conn.close()

    @_serialized
    def activity_deletion_scope(self, project_id: int, tasks: list[dict]) -> dict:
        from .activity_deletion import build_scope, counts_for
        scope = build_scope(self, project_id, tasks)
        scope["counts"] = counts_for(self, scope)
        return scope

    @_serialized
    def marketplace_order_ids(self) -> set[str]:
        """供 CPP 清理共享闲鱼缓存时保护 B站订单。"""
        return {str(row[0]).strip() for row in self.conn.execute("SELECT DISTINCT xianyu_order_id FROM audit_applications WHERE xianyu_order_id<>''").fetchall()}

    @_serialized
    def correct_application_order_ids(self, task_ids: list[str], old_id: str, new_id: str, owner_id: int) -> int:
        """更正指定申请的闲鱼关联号，不修改票务订单、执行状态或时间。"""
        placeholders = ",".join("?" for _ in task_ids)
        if not placeholders:
            return 0
        try:
            conflicts = self.conn.execute(
                "SELECT 1 FROM audit_applications WHERE xianyu_order_id=? AND owner_admin_id<>? LIMIT 1",
                (new_id, owner_id),
            ).fetchone()
            if conflicts:
                raise ValueError("新订单号已关联其他代理，无法修改")
            rows = self.conn.execute(
                f"SELECT task_id,xianyu_order_id,owner_admin_id FROM audit_applications WHERE task_id IN ({placeholders})",
                tuple(task_ids),
            ).fetchall()
            if len(rows) != len(task_ids) or any(str(row[1] or "").strip() != old_id or int(row[2] or 0) != owner_id for row in rows):
                raise ValueError("订单记录已变化，请刷新后再修改")
            runtime_update = getattr(self, "_correct_runtime_order_ids", None)
            if runtime_update:
                runtime_update(task_ids, old_id, new_id)
            self.conn.execute(
                f"UPDATE audit_applications SET xianyu_order_id=? WHERE task_id IN ({placeholders})",
                (new_id, *task_ids),
            )
            self.conn.commit()
            return len(rows)
        except BaseException:
            self.conn.rollback()
            raise

    @_serialized
    def delete_activity_records(self, scope: dict) -> dict:
        from .activity_deletion import purge_records
        try:
            runtime_cleanup = getattr(self, "_delete_activity_runtime", None)
            if runtime_cleanup:
                runtime_cleanup(scope)
            counts = purge_records(self, scope)
            self.conn.commit()
            return counts
        except BaseException:
            self.conn.rollback()
            raise
