"""Store 持久化测试：detail 字段 roundtrip + 老库迁移（ALTER TABLE）。

results 表新增 detail 列。新库直接带列；老库（无 detail）打开时需 ALTER 补列，
否则 INSERT 报错、历史失败原文丢失。这里把这两条都焊死。
"""
import sqlite3
import threading
from types import SimpleNamespace

from src import api as api_mod
from src.models import AttemptResult, Buyer, Job
from src.store import Store


def _result(job_id="job-1", success=False, reason="sold_out",
            detail="日志尾巴\n(exit=1)", ts=None, order_created_at=0):
    values = dict(
        job_id=job_id, task_id="t1", worker_id="w1",
        success=success, reason=reason, detail=detail, buyers_secured=[],
        order_created_at=order_created_at)
    if ts is not None:
        values["ts"] = ts
    return AttemptResult(**values)


def _job(job_id="job-1", project_id=42, screen_id=7, sku_id=99,
         owner_admin_id=7, task_id="ComicQuest VIP",
         screen_name="", sku_desc="", count=1, deadline=1000.0,
         worker_id="w1", account_id="test_1"):
    return Job.build(
        job_id=job_id, task_id=task_id, worker_id=worker_id, program="test",
        project_id=project_id, screen_id=screen_id, sku_id=sku_id, count=count, pay_money=39800,
        screen_name=screen_name, sku_desc=sku_desc,
        deadline=deadline,
        account={"account_id": account_id, "uid": 1, "username": "阿强", "cookie": {},
                 "owner_admin_id": owner_admin_id},
        buyers=[Buyer(id=501, name="甲"), Buyer(id=502, name="乙")])


def test_detail_roundtrip(tmp_path):
    """新库：detail 写入后能从 get_recent_results 读回。"""
    store = Store(db_path=str(tmp_path / "new.db"))
    store.record_result(_result(detail="获取项目票务信息失败\n(exit=1)"))
    rows = store.get_recent_results(10)
    store.close()
    assert len(rows) == 1
    assert rows[0]["detail"] == "获取项目票务信息失败\n(exit=1)"
    assert rows[0]["reason"] == "sold_out"


def test_success_result_persisted(tmp_path):
    store = Store(db_path=str(tmp_path / "ok.db"))
    store.record_result(_result(job_id="job-ok", success=True, reason="ok", detail=""))
    rows = store.get_recent_results(10)
    store.close()
    assert rows[0]["success"] == 1
    assert rows[0]["detail"] in ("", None)


def test_platform_order_created_at_roundtrip_and_audit_projection(tmp_path):
    store = Store(db_path=str(tmp_path / "order-created-at.db"))
    store.record_attempt(_job(job_id="job-order-time"))
    store.record_result(_result(
        job_id="job-order-time",
        success=True,
        reason="ok",
        ts=1_234.0,
        order_created_at=1_200.0,
    ))

    assert store.get_result("job-order-time")["order_created_at"] == 1_200.0
    rows = store.get_audit_attempts()
    store.close()

    assert rows[0]["order_created_at"] == 1_200.0
    assert rows[0]["result_ts"] == 1_234.0


def test_order_status_history_keeps_latest_successful_detection(tmp_path):
    store = Store(str(tmp_path / "status-history.db"))
    assert store.record_order_statuses([{
        "account_id": "bili_42",
        "order_id": "order-1",
        "status": 4,
        "status_text": "已取消",
        "state": "cancelled",
        "ctime": "2026-08-08 01:02:03",
        "refreshed_at": 200.0,
    }]) == 1
    # 较旧的检测不能覆盖最后一次检测结果。
    store.record_order_statuses([{
        "account_id": "bili_42",
        "order_id": "order-1",
        "status": 2,
        "status_text": "已完成",
        "state": "completed",
        "refreshed_at": 100.0,
    }])

    status = store.get_order_statuses("bili_42", {"order-1"})["order-1"]
    assert status["status_text"] == "已取消"
    assert status["state"] == "cancelled"
    assert status["found"] is True
    store.close()


def test_order_status_history_backfills_missing_result_creation_time(tmp_path):
    store = Store(str(tmp_path / "status-order-time.db"))
    store.record_attempt(_job(job_id="job-status-time", account_id="bili_42"))
    store.record_result(_result(
        job_id="job-status-time",
        success=True,
        reason="ok",
        ts=1_786_082_657.0,
    ).model_copy(update={"order_id": "order-with-deleted-list-entry"}))

    store.record_order_statuses([{
        "account_id": "bili_42",
        "order_id": "order-with-deleted-list-entry",
        "status": 4,
        "status_text": "已取消",
        "state": "cancelled",
        "ctime": "2026/08/07 14:10:36",
        "refreshed_at": 1_786_196_000.0,
    }])

    assert store.get_result("job-status-time")["order_created_at"] == 1_786_083_036.0
    assert store.get_audit_attempts()[0]["order_created_at"] == 1_786_083_036.0
    store.close()


def test_order_status_history_preserves_platform_state_without_rewriting(tmp_path):
    store = Store(str(tmp_path / "status-history.db"))
    store.record_order_statuses([{
        "account_id": "bili_42",
        "order_id": "order-refunded",
        "status": 2,
        "refund_status": 4,
        "status_text": "已退款",
        "state": "refunded",
        "refreshed_at": 200.0,
    }])
    status = store.get_order_statuses("bili_42", {"order-refunded"})["order-refunded"]
    assert status["refund_status"] == 4
    assert status["status_text"] == "已退款"
    assert status["state"] == "refunded"
    store.close()


def test_audit_attempts_include_last_confirmed_platform_status(tmp_path):
    store = Store(str(tmp_path / "audit-platform-status.db"))
    store.record_attempt(_job(job_id="job-status", account_id="bili_42"))
    store.record_result(_result(
        job_id="job-status",
        success=True,
        reason="ok",
        ts=300.0,
    ))
    store.conn.execute(
        "UPDATE results SET order_id='order-status' WHERE job_id='job-status'"
    )
    store.conn.commit()
    store.record_order_statuses([{
        "account_id": "bili_42",
        "order_id": "order-status",
        "status": 4,
        "refund_status": 0,
        "status_text": "已取消",
        "state": "cancelled",
        "ctime": "2026-08-08 01:02:03",
        "refreshed_at": 400.0,
    }])

    row = store.get_audit_attempts()[0]
    store.close()

    assert row["platform_status"] == 4
    assert row["platform_refund_status"] == 0
    assert row["platform_status_text"] == "已取消"
    assert row["platform_status_state"] == "cancelled"
    assert row["platform_status_refreshed_at"] == 400.0


def test_first_worker_output_is_real_start_evidence(tmp_path):
    store = Store(db_path=str(tmp_path / "worker-output-start.db"))
    store.record_attempt(_job(job_id="job-start-evidence"))
    store.mark_attempt_started("job-start-evidence", started_at=1_300.0)

    assert store.record_worker_logs(
        "w1",
        job_id="job-start-evidence",
        task_id="t1",
        lines=["黑盒返回了 429"],
        ts=1_100.0,
    )

    row = store.get_audit_attempts()[0]
    store.close()
    assert row["started_at"] == 1_100.0


def test_concurrent_result_writes_report_success_and_are_retrievable(tmp_path):
    store = Store(db_path=str(tmp_path / "concurrent.db"))
    ready = threading.Barrier(8)
    outcomes = []

    def write_result(index):
        ready.wait()
        outcomes.append(store.record_result(_result(
            job_id=f"job-{index}",
            success=index % 2 == 0,
        )))

    threads = [
        threading.Thread(target=write_result, args=(index,))
        for index in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert outcomes == [True] * 8
    assert len(store.get_recent_results(20)) == 8
    store.close()


def test_collector_acknowledges_result_only_after_durable_write():
    from src.collector import Collector

    result = _result(job_id="retry-after-db-failure")

    class RetryBus:
        def __init__(self):
            self.pending = result
            self.acks = 0

        def pop_result(self, timeout=0):
            return self.pending

        def ack_result(self):
            self.acks += 1
            self.pending = None

        def publish(self, _event):
            pass

    class RetryStore:
        def __init__(self):
            self.writes = 0
            self.saved = None

        def get_unresolved_biliticket_results(self, _since):
            return []

        def get_result(self, _job_id):
            return self.saved

        def record_result(self, value):
            self.writes += 1
            if self.writes == 1:
                return False
            self.saved = value.to_dict()
            return True

    class SilentNotifier:
        enabled = False
        on_success = False
        on_failure = False

        def wants(self, _success):
            return False

    bus = RetryBus()
    store = RetryStore()
    collector = Collector(
        bus=bus,
        store=store,
        notifier=SilentNotifier(),
    )

    collector._drain_results()
    assert store.writes == 1
    assert bus.acks == 0

    collector._drain_results()
    assert store.writes == 2
    assert bus.acks == 1
    collector._biliticket_order_pool.shutdown(
        wait=False,
        cancel_futures=True,
    )


def test_migration_from_old_schema(tmp_path):
    """老库（results 无 detail 列）打开时应自动 ALTER 补列，且后续写入正常。"""
    db = str(tmp_path / "old.db")
    # 手造一个老 schema 的库（无 detail 列）
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE results (
            job_id TEXT PRIMARY KEY, task_id TEXT, worker_id TEXT NOT NULL,
            success INTEGER NOT NULL, order_id TEXT, reason TEXT,
            buyers_secured TEXT, ts REAL
        );
    """)
    conn.execute("INSERT INTO results VALUES (?,?,?,?,?,?,?,?)",
                 ("old-job", "t0", "w0", 0, "", "timeout", "[]", 1.0))
    conn.commit()
    conn.close()

    # 打开 Store → 应迁移补列，不报错
    store = Store(db_path=db)
    store.record_result(_result(job_id="new-job", detail="新写入的 detail"))
    rows = {r["job_id"]: r for r in store.get_recent_results(10)}
    store.close()

    assert "detail" in rows["new-job"]
    assert rows["new-job"]["detail"] == "新写入的 detail"
    assert rows["old-job"]["detail"] in ("", None)   # 老行迁移后 detail 为 NULL


# ── 审计字段（attempts 扩列 + JOIN）──

def test_audit_fields_join(tmp_path):
    """record_attempt 落活动/场次/票档/账号/购票人名，get_recent_results JOIN 带出。"""
    store = Store(db_path=str(tmp_path / "audit.db"))
    store.record_attempt(_job(job_id="job-a", project_id=42, screen_id=7, sku_id=99))
    store.record_result(_result(job_id="job-a", success=True, reason="ok", detail=""))
    rows = store.get_recent_results(10)
    store.close()
    assert len(rows) == 1
    r = rows[0]
    assert r["project_id"] == 42 and r["screen_id"] == 7 and r["sku_id"] == 99
    assert r["pay_money"] == 39800
    assert r["account_label"] == "阿强"
    assert r["buyer_names"] == ["甲", "乙"]   # JSON 落库后反解为 list


def test_recent_audit_results_can_return_every_row_after_cutoff(tmp_path):
    store = Store(db_path=str(tmp_path / "all-audit.db"))
    for index in range(60):
        job_id = f"job-{index}"
        store.record_attempt(_job(job_id=job_id))
        store.record_result(_result(job_id=job_id, success=True, reason="ok", ts=index + 1))

    rows = store.get_recent_audit_results(None)
    store.close()

    assert len(rows) == 60
    assert rows[0]["job_id"] == "job-59"
    assert rows[-1]["job_id"] == "job-0"


def test_audit_attempts_preserve_real_lifecycle_and_ticket_count(tmp_path):
    store = Store(db_path=str(tmp_path / "audit-lifecycle.db"))
    store.record_attempt(_job(
        job_id="queued",
        owner_admin_id=7,
        count=2,
        deadline=2_000.0,
    ))
    store.record_attempt(_job(
        job_id="finished",
        owner_admin_id=7,
        count=2,
        deadline=2_000.0,
    ))
    store.mark_attempt_started("finished", started_at=1_100.0)
    store.record_result(_result(
        job_id="finished",
        success=True,
        reason="ok",
        detail="",
        ts=1_200.0,
    ))
    store.record_attempt(_job(
        job_id="other-owner",
        owner_admin_id=8,
        deadline=3_000.0,
    ))

    rows = {row["job_id"]: row for row in store.get_audit_attempts(owner_admin_id=7)}
    store.close()

    assert set(rows) == {"queued", "finished"}
    assert rows["queued"]["started_at"] is None
    assert rows["queued"]["result_recorded"] is False
    assert rows["queued"]["result_success"] is None
    assert rows["finished"]["started_at"] == 1_100.0
    assert rows["finished"]["result_recorded"] is True
    assert rows["finished"]["result_success"] is True
    assert rows["finished"]["ticket_count"] == 2


def test_history_audit_attempts_applies_admin_owner_scope(monkeypatch):
    requested_owners = []

    class AuditStore:
        def get_audit_attempts(self, owner_admin_id=None, limit=None, owner_admin_ids=None):
            requested_owners.append(owner_admin_id)
            assert limit == api_mod.ADMIN_AUDIT_DEFAULT_ROWS
            assert owner_admin_ids is None
            return [{"job_id": "owned", "owner_admin_id": 7}]

        def get_audit_applications(self, owner_admin_id=None, limit=None, owner_admin_ids=None):
            return []

    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7,
        "username": "admin-7",
        "role": "admin",
    }))
    monkeypatch.setattr(api_mod, "_store", AuditStore())

    assert api_mod.history_audit_attempts(request) == [{
        "job_id": "owned",
        "owner_admin_id": 7,
        "owner_admin_name": "admin-7",
    }]
    assert requested_owners == [7]


def test_admin_audit_default_keeps_two_thousand_rows():
    assert api_mod.ADMIN_AUDIT_DEFAULT_ROWS == 2_000
    assert api_mod.ADMIN_AUDIT_MAX_ROWS == 2_000


def test_audit_applications_include_unassigned_rejected_and_manual_submissions(tmp_path):
    store = Store(db_path=str(tmp_path / "audit-applications.db"))
    applications = [
        {
            "task_id": "user-rejected",
            "xianyu_order_id": "3316528560039024990",
            "source": "",
            "created_at": 100.0,
            "project_id": 42,
            "label": "无畏契约 8月7日 看台票",
            "deadline": "2026-08-07 10:00:00",
            "screen_name": "8月7日",
            "sku_desc": "看台票",
            "count": 2,
            "owner_admin_id": 7,
            "status": "rejected",
            "job_id": "",
            "buyer_snapshot": [{"name": "甲"}, {"name": "乙"}],
        },
        {
            "task_id": "admin-pending",
            "source": "admin_manual",
            "created_at": 200.0,
            "project_id": 42,
            "label": "无畏契约 8月7日 看台票",
            "deadline": "2026-08-07 14:00:00",
            "screen_name": "8月7日",
            "sku_desc": "看台票",
            "count": 1,
            "owner_admin_id": 7,
            "status": "pending_review",
            "job_id": "",
        },
        {
            "task_id": "other-owner",
            "created_at": 300.0,
            "project_id": 99,
            "deadline": "2026-08-08 10:00:00",
            "owner_admin_id": 8,
        },
    ]

    assert store.record_applications(applications) == [True, True, True]
    rows = store.get_audit_applications(owner_admin_id=7)
    assert [row["application_task_id"] for row in rows] == [
        "admin-pending", "user-rejected",
    ]
    assert rows[0]["application_source"] == "admin_manual"
    assert rows[0]["application_status"] == "pending_review"
    assert rows[1]["application_source"] == "public_user"
    assert rows[1]["application_status"] == "rejected"
    assert rows[1]["buyer_names"] == ["甲", "乙"]
    assert rows[1]["xianyu_order_id"] == "3316528560039024990"
    assert rows[1]["project_name"] == "无畏契约"

    # 后续状态同步没有携带闲鱼订单号时，不得抹掉申请时保存的值。
    assert store.record_application({
        "task_id": "user-rejected",
        "updated_at": 400.0,
        "owner_admin_id": 7,
        "status": "terminated",
    }) is True
    refreshed = {
        row["application_task_id"]: row
        for row in store.get_audit_applications(owner_admin_id=7)
    }
    assert refreshed["user-rejected"]["xianyu_order_id"] == "3316528560039024990"

    store.clear_audit(cleared_at=150.0)
    assert [
        row["application_task_id"]
        for row in store.get_audit_applications(owner_admin_id=7)
    ] == ["admin-pending"]
    store.close()


def test_audit_applications_keep_submitted_window_when_later_batch_exists(tmp_path):
    store = Store(db_path=str(tmp_path / "audit-window.db"))
    applications = [
        {
            "task_id": "valid-10",
            "worker_id": "worker-valid",
            "created_at": 90.0,
            "project_id": 42,
            "deadline": 100.0,
            "owner_admin_id": 8,
        },
        {
            "task_id": "stale-10",
            "worker_id": "worker-stale",
            "created_at": 150.0,
            "project_id": 42,
            "deadline": 100.0,
            "owner_admin_id": 7,
            "job_id": "",
        },
        {
            "task_id": "valid-20",
            "worker_id": "worker-later",
            "created_at": 160.0,
            "project_id": 42,
            "deadline": 200.0,
            "owner_admin_id": 8,
        },
    ]

    assert store.record_applications(applications) == [True, True, True]
    stale = store.get_audit_applications(owner_admin_id=7)[0]

    assert stale["submitted_deadline"] == 100.0
    assert stale["deadline"] == 100.0
    assert stale["deadline_corrected"] is False
    assert stale["application_worker_id"] == "worker-stale"
    store.close()


def test_history_audit_applications_applies_admin_owner_scope(monkeypatch):
    requested_owners = []

    class AuditStore:
        def get_audit_attempts(self, owner_admin_id=None, limit=None, owner_admin_ids=None):
            return []

        def get_audit_applications(self, owner_admin_id=None, limit=None, owner_admin_ids=None):
            requested_owners.append(owner_admin_id)
            assert limit == api_mod.ADMIN_AUDIT_DEFAULT_ROWS
            assert owner_admin_ids is None
            return [{"application_task_id": "owned", "owner_admin_id": 7}]

    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7,
        "username": "admin-7",
        "role": "admin",
    }))
    monkeypatch.setattr(api_mod, "_store", AuditStore())

    assert api_mod.history_audit_applications(request) == [{
        "application_task_id": "owned",
        "owner_admin_id": 7,
        "owner_admin_name": "admin-7",
    }]
    assert requested_owners == [7]


def test_audit_results_infer_specific_project_name_for_legacy_labels(tmp_path):
    store = Store(db_path=str(tmp_path / "audit-project-name.db"))
    rich_title = "V26无畏巡回成都站 - 2026 VCT CN联赛第二赛段季后赛后五日"
    store.record_attempt(_job(
        job_id="rich",
        project_id=1004536,
        task_id=f"{rich_title} 2026-08-23 16:00 看台一等座205区",
        screen_name="2026-08-23 16:00",
        sku_desc="看台一等座205区",
    ))
    store.record_result(_result(job_id="rich", success=True, reason="ok", ts=2))
    store.record_attempt(_job(
        job_id="generic",
        project_id=1004536,
        task_id="无畏契约季后赛",
        screen_name="2026-08-21 16:00",
        sku_desc="看台二等座207区",
    ))
    store.record_result(_result(job_id="generic", success=True, reason="ok", ts=1))

    rows = store.get_recent_audit_results(None)
    store.close()

    assert {row["project_name"] for row in rows} == {rich_title}


def test_legacy_dashboard_history_limit_50_returns_complete_audit(monkeypatch):
    requested_limits = []

    class AuditStore:
        def get_recent_audit_results(self, limit, owner_admin_id=None):
            requested_limits.append((limit, owner_admin_id))
            return []

    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 1,
        "username": "root",
        "role": "super_admin",
    }))
    monkeypatch.setattr(api_mod, "_store", AuditStore())

    assert api_mod.history_results(request, limit=50) == []
    assert requested_limits == [(None, None)]


def test_result_without_attempt_left_join(tmp_path):
    """没有对应 attempts 行的结果（LEFT JOIN 兜底）：审计字段为 None / 空 list，不报错。"""
    store = Store(db_path=str(tmp_path / "lonely.db"))
    store.record_result(_result(job_id="orphan", success=False))
    rows = store.get_recent_results(10)
    store.close()
    assert rows[0]["project_id"] is None
    assert rows[0]["buyer_names"] == []


def test_attempt_context_keeps_owner_for_per_admin_push(tmp_path):
    store = Store(db_path=str(tmp_path / "owner.db"))
    assert store.record_attempt(_job(job_id="owned-job")) is True
    context = store.get_attempt("owned-job")
    store.close()
    assert context["owner_admin_id"] == 7


def test_owner_filter_is_applied_before_audit_limit(tmp_path):
    """其他管理员的新记录不能把本管理员的历史记录挤出 LIMIT 窗口。"""
    store = Store(db_path=str(tmp_path / "owner-before-limit.db"))
    store.record_attempt(_job(job_id="owner-7", owner_admin_id=7))
    store.record_result(_result(job_id="owner-7", success=True, ts=1))
    for index in range(5):
        job_id = f"owner-8-{index}"
        store.record_attempt(_job(job_id=job_id, owner_admin_id=8))
        store.record_result(_result(job_id=job_id, success=True, ts=10 + index))

    rows = store.get_recent_audit_results(1, owner_admin_id=7)
    assert [row["job_id"] for row in rows] == ["owner-7"]
    assert rows[0]["owner_admin_id"] == 7
    assert store.metrics(owner_admin_id=7)["total_orders"] == 1
    assert store.metrics(owner_admin_id=8)["total_orders"] == 5
    store.close()


def test_legacy_attempt_owner_is_backfilled_and_can_be_reassigned(tmp_path):
    store = Store(db_path=str(tmp_path / "owner-migration.db"))
    assert store.record_attempt(_job(job_id="legacy-owner")) is True
    store.conn.execute(
        "UPDATE attempts SET owner_admin_id=0 WHERE job_id='legacy-owner'"
    )
    store.conn.commit()

    assert store.backfill_attempt_owners(
        {"legacy-owner": 11}, {"test_1": 12}, 1
    ) == 1
    assert store.get_attempt("legacy-owner")["owner_admin_id"] == 11
    assert store.reassign_attempt_owner("test_1", 13) == 1
    assert store.get_attempt("legacy-owner")["owner_admin_id"] == 13
    store.close()


def test_attempts_migration_from_old_schema(tmp_path):
    """老 attempts 库（仅 6 列）打开时自动补审计列，record_attempt 不报错且字段写入。"""
    db = str(tmp_path / "old_attempts.db")
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE attempts (
            job_id TEXT PRIMARY KEY, task_id TEXT, worker_id TEXT NOT NULL,
            program TEXT, buyer_ids TEXT, created_at REAL
        );
    """)
    conn.execute("INSERT INTO attempts VALUES (?,?,?,?,?,?)",
                 ("old-att", "t0", "w0", "test_driver", "[1]", 1.0))
    conn.commit()
    conn.close()

    store = Store(db_path=db)
    store.record_attempt(_job(job_id="new-att", project_id=7))
    store.record_result(_result(job_id="new-att", success=True, reason="ok", detail=""))
    rows = {r["job_id"]: r for r in store.get_recent_results(10)}
    attempt = store.get_attempt("new-att")
    store.close()
    assert rows["new-att"]["project_id"] == 7
    assert rows["new-att"]["buyer_names"] == ["甲", "乙"]
    assert attempt["ticket_count"] == 1


# ── metrics() SQL 聚合 ──

def test_metrics_basic(tmp_path):
    """订单指标只按已实际启动的进程计数，控制类结果不污染原因分布。"""
    store = Store(db_path=str(tmp_path / "met.db"))
    for job_id in ("j1", "j2", "j3", "j4"):
        store.record_attempt(_job(job_id=job_id))
        store.mark_attempt_started(job_id, started_at=1000.0)
    store.record_result(_result(job_id="j1", success=True, reason="ok", detail=""))
    store.record_result(_result(job_id="j2", success=False, reason="manual_cloud_release", detail=""))
    store.record_result(_result(job_id="j3", success=False, reason="sold_out", detail=""))
    store.record_result(_result(job_id="j4", success=False, reason="manual_pause", detail=""))
    m = store.metrics()
    assert m["total_orders"] == 4
    assert m["total_attempts"] == 4
    assert m["success_count"] == 1
    assert abs(m["success_rate"] - 0.25) < 1e-9
    assert m["reasons"] == {"ok": 1, "not_secured": 1}
    assert [r["job_id"] for r in store.get_recent_audit_results(10)] == ["j2", "j1"]
    store.close()


def test_metrics_empty(tmp_path):
    store = Store(db_path=str(tmp_path / "empty.db"))
    m = store.metrics()
    assert m["total_orders"] == 0
    assert m["total_attempts"] == 0
    assert m["success_count"] == 0
    assert m["success_rate"] == 0
    assert m["reasons"] == {}
    store.close()


def test_unstarted_assignment_is_not_an_order(tmp_path):
    store = Store(db_path=str(tmp_path / "unstarted.db"))
    store.record_attempt(_job(job_id="queued"))
    store.record_result(_result(job_id="queued", reason="manual_cloud_release"))

    assert store.metrics()["total_orders"] == 0
    assert store.get_recent_audit_results(10) == []
    assert store.is_attempt_started("queued") is False
    store.close()


def test_process_start_log_marks_order_even_when_job_started_event_is_missing(tmp_path):
    store = Store(db_path=str(tmp_path / "start-log.db"))
    store.record_attempt(_job(job_id="started-from-log"))

    store.record_worker_log(
        "w1",
        job_id="started-from-log",
        task_id="t1",
        line="[ticket-dispatcher] biliticket 黑盒进程已拉起，job=started-from-log",
        ts=200.0,
    )

    assert store.is_attempt_started("started-from-log") is True
    assert store.metrics()["total_orders"] == 1
    store.close()


def test_worker_log_batch_preserves_order_and_marks_process_started(tmp_path):
    store = Store(db_path=str(tmp_path / "worker-log-batch.db"))
    store.record_attempt(_job(job_id="batch-start"))

    store.record_worker_logs(
        "w1",
        job_id="batch-start",
        task_id="t1",
        lines=[
            "准备启动",
            "",
            "[ticket-dispatcher] biliticket 黑盒进程已拉起，job=batch-start",
            "进入轮询",
        ],
        ts=205.0,
    )

    assert [
        item["line"] for item in store.get_worker_logs("w1", 10)
    ] == [
        "准备启动",
        "[ticket-dispatcher] biliticket 黑盒进程已拉起，job=batch-start",
        "进入轮询",
    ]
    assert store.is_attempt_started("batch-start") is True
    store.close()


def test_worker_log_batch_reports_persistence_failure(tmp_path):
    store = Store(db_path=str(tmp_path / "closed-worker-log.db"))
    store.close()

    assert store.record_worker_logs(
        "w1",
        job_id="closed",
        lines=["不会静默报告成功"],
        ts=206.0,
    ) is False


def test_worker_log_event_replay_is_idempotent(tmp_path):
    store = Store(db_path=str(tmp_path / "worker-log-replay.db"))
    for _ in range(2):
        assert store.record_worker_logs(
            "w1",
            job_id="job-1",
            lines=["尾行一", "尾行二"],
            ts=205.0,
            source_event_uid="event-fixed",
        ) is True
    assert [row["line"] for row in store.get_worker_logs("w1", 10)] == [
        "尾行一",
        "尾行二",
    ]
    store.close()


def test_released_public_task_can_read_persisted_worker_logs(tmp_path, monkeypatch):
    store = Store(db_path=str(tmp_path / "historical-worker-log.db"))
    store.record_worker_logs(
        "released-worker",
        job_id="job-restored",
        task_id="task-restored",
        lines=["相同二维码横条", "相同二维码横条", "啊~肘击成功了~♡~"],
        ts=205.0,
    )

    class HistoricalBus:
        @staticmethod
        def recent_events(_limit):
            return []

        @staticmethod
        def mark_log_interest(*_args, **_kwargs):
            raise AssertionError("已释放 Worker 不应建立实时订阅")

    monkeypatch.setattr(api_mod, "_store", store)
    monkeypatch.setattr(api_mod, "_bus", HistoricalBus())
    monkeypatch.setattr(api_mod, "list_workers", lambda _request=None: {})
    monkeypatch.setattr(api_mod, "_public_task_snapshot", lambda: [{
        "task_id": "task-restored",
        "job_id": "job-restored",
        "worker_id": "released-worker",
        "owner_admin_id": 7,
        "status": "success",
    }])
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7,
        "username": "owner",
        "role": "admin",
    }))

    recent = api_mod.recent_worker_logs("released-worker", request, limit=1000)
    watched = api_mod.watch_worker_logs("released-worker", request, ttl=30)

    assert [row["line"] for row in recent["lines"]] == [
        "相同二维码横条",
        "相同二维码横条",
        "啊~肘击成功了~♡~",
    ]
    assert watched["historical"] is True
    store.close()


def test_collector_retries_worker_log_event_after_store_failure():
    from src.collector import Collector

    event = {
        "seq": 1,
        "type": "worker_log",
        "worker_id": "w1",
        "job_id": "j1",
        "task_id": "t1",
        "lines": ["普通日志"],
        "ts": 207.0,
    }

    class FakeBus:
        def events_since(self, seq, n=200):
            return [event] if seq < event["seq"] else []

    class FakeStore:
        def __init__(self):
            self.outcomes = iter([False, True])

        def get_unresolved_biliticket_results(self, _since):
            return []

        def record_worker_logs(self, *args, **kwargs):
            return next(self.outcomes)

    class FakeNotifier:
        pass

    collector = Collector(
        bus=FakeBus(),
        store=FakeStore(),
        notifier=FakeNotifier(),
    )

    collector._drain_worker_events()
    assert collector._last_event_seq == 0

    collector._drain_worker_events()
    assert collector._last_event_seq == 1
    collector._biliticket_order_pool.shutdown(
        wait=False,
        cancel_futures=True,
    )


def test_attempt_recorded_after_start_log_is_backfilled_and_repeat_keeps_start(tmp_path):
    store = Store(db_path=str(tmp_path / "start-race.db"))
    store.record_worker_log(
        "w1",
        job_id="start-race",
        task_id="t1",
        line="[ticket-dispatcher] biliticket 黑盒进程已拉起，job=start-race",
        ts=210.0,
    )

    store.record_attempt(_job(job_id="start-race"))
    assert store.is_attempt_started("start-race") is True

    # 重复同步 Job 配置不能用 REPLACE 把 started_at 重新置空。
    store.record_attempt(_job(job_id="start-race", sku_id=100))
    assert store.is_attempt_started("start-race") is True
    assert store.metrics()["total_orders"] == 1
    store.close()


def test_success_result_is_fallback_proof_that_order_started(tmp_path):
    store = Store(db_path=str(tmp_path / "success-start.db"))
    store.record_attempt(_job(job_id="success-without-event"))

    store.record_result(_result(
        job_id="success-without-event",
        success=True,
        reason="ok",
        detail="",
        ts=220.0,
    ))

    assert store.is_attempt_started("success-without-event") is True
    assert store.metrics()["total_orders"] == 1
    assert store.metrics()["success_count"] == 1
    assert [r["job_id"] for r in store.get_recent_audit_results(10)] == [
        "success-without-event"
    ]
    store.close()


def test_clear_audit_preserves_order_truth_and_hides_old_display_data(tmp_path):
    """清空只重置审计视图，不能再删除任务状态所依赖的 attempt/result。"""
    store = Store(db_path=str(tmp_path / "clear.db"))
    store.record_attempt(_job(job_id="before-clear"))
    store.mark_attempt_started("before-clear", started_at=10.0)
    store.record_result(_result(
        job_id="before-clear", success=True, reason="ok",
        detail="", ts=20.0,
    ))
    store.record_worker_event("w1", "online", "old worker event")
    store.record_operation("manual_pause", task_id="t1", ts=30.0)

    cutoff = store.clear_audit(cleared_at=100.0)

    assert cutoff == 100.0
    assert store.get_attempt("before-clear") is not None
    assert store.get_result("before-clear")["success"] == 1
    assert store.get_recent_audit_results(10) == []
    assert store.get_worker_events(limit=10) == []
    assert store.get_operation_events(limit=10) == []
    assert store.metrics()["total_orders"] == 0
    assert store.metrics()["success_count"] == 0

    store.record_attempt(_job(job_id="after-clear"))
    store.mark_attempt_started("after-clear", started_at=110.0)
    store.record_result(_result(
        job_id="after-clear", success=True, reason="ok",
        detail="", ts=120.0,
    ))

    assert [r["job_id"] for r in store.get_recent_audit_results(10)] == ["after-clear"]
    assert store.metrics()["total_orders"] == 1
    assert store.metrics()["success_count"] == 1
    store.close()


def test_operation_and_worker_logs_roundtrip(tmp_path):
    store = Store(db_path=str(tmp_path / "ops_logs.db"))
    store.record_operation("public_task_approved", label="任务A", task_id="t-a", worker_id="w1", detail="通过")
    store.record_worker_log("w1", job_id="j1", task_id="t-a", line="BHYG line", ts=123.0)
    ops = store.get_operation_events(10)
    logs = store.get_worker_logs("w1", 10)
    store.close()
    assert ops[0]["action"] == "public_task_approved"
    assert ops[0]["label"] == "任务A"
    assert logs == [{"worker_id": "w1", "job_id": "j1", "task_id": "t-a", "line": "BHYG line", "ts": 123.0}]


def test_backfill_manual_termination_results_uses_persisted_terminal_operation(tmp_path):
    store = Store(db_path=str(tmp_path / "manual-termination-backfill.db"))
    store.record_attempt(_job(job_id="stopped", worker_id="worker-stopped"))
    store.mark_attempt_started("stopped", started_at=100.0)
    store.record_operation(
        "cloud_instance_stop_requested",
        task_id="utask-stopped",
        worker_id="worker-stopped",
        detail="停止 i-stopped，StoppedMode=StopCharging",
        ts=150.0,
    )
    store.record_attempt(_job(job_id="still-running", worker_id="worker-running"))
    store.mark_attempt_started("still-running", started_at=100.0)

    repaired = store.backfill_manual_termination_results(since_ts=0)

    assert repaired == 1
    result = store.get_result("stopped")
    assert result["success"] == 0
    assert result["reason"] == "manual_instance_stop"
    assert result["detail"] == "停止 i-stopped，StoppedMode=StopCharging"
    assert result["ts"] == 150.0
    assert store.get_result("still-running") is None
    assert store.backfill_manual_termination_results(since_ts=0) == 0
    store.close()
