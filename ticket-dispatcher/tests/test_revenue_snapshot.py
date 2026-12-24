from src.revenue_snapshot import RevenueSnapshotHistory
from src.store import Store


def test_revenue_history_matches_redispatched_success_to_the_same_owner(tmp_path):
    store = Store(str(tmp_path / "audit.db"))
    try:
        store.conn.executemany(
            "INSERT INTO attempts (job_id,worker_id,owner_admin_id,project_id,account_id,created_at) VALUES (?,?,?,?,?,?)",
            [
                ("historic", "worker", 7, 1001, "account", 10),
                ("redispatched", "worker", 7, 1001, "account", 20),
                ("other-owner", "worker", 9, 1001, "account", 30),
            ],
        )
        store.conn.executemany(
            "INSERT INTO results (job_id,worker_id,success,order_id,ts) VALUES (?,?,?,?,?)",
            [("historic", "worker", 1, "ticket-1", 11), ("other-owner", "worker", 1, "ticket-2", 31)],
        )
        store.conn.executemany(
            "INSERT INTO audit_applications (task_id,job_id,worker_id,owner_admin_id,project_id,project_name,account_id,created_at,deadline,xianyu_order_id)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                ("application", "redispatched", "worker", 7, 1001, "历史活动", "account", 10, 10, "123456789012"),
                ("empty", "", "", 7, 1002, "无成功订单活动", "", 20, 20, ""),
            ],
        )
        store.conn.commit()
        rows = store.get_revenue_success_rows((7,))
        successes = [row for row in rows if row.get("result_success")]
        assert [(row["job_id"], row["xianyu_order_id"]) for row in successes] == [("historic", "123456789012")]
        assert {row["project_id"] for row in rows} == {1001, 1002}
        other = store.get_revenue_success_rows((9,))
        assert len(other) == 1 and other[0]["xianyu_order_id"] is None
    finally:
        store.close()


def test_revenue_cursor_returns_only_changes_and_is_scoped():
    history = RevenueSnapshotHistory()
    first = {"job_id": "first", "order_id": "ticket-1"}
    second = {"job_id": "second", "order_id": "ticket-2"}
    old_price = {"order_id": "order", "amount_cents": 100}
    new_price = {**old_price, "amount_cents": 200}

    full = history.changes("agent", "", rows=[first], prices=[old_price])
    assert full["full"] and full["rows"] == [first] and full["orders"] == [old_price]
    unchanged = history.changes("agent", full["cursor"], rows=[first], prices=[old_price])
    assert not unchanged["full"] and unchanged["rows"] == unchanged["orders"] == []
    delta = history.changes("agent", full["cursor"], rows=[first, second], prices=[new_price])
    assert not delta["full"] and delta["rows"] == [second] and delta["orders"] == [new_price]
    removed = history.changes("agent", delta["cursor"], rows=[second], prices=[])
    assert removed["removed_rows"] == ["first"] and removed["removed_orders"] == ["order"]
    assert history.changes("another agent", full["cursor"], rows=[first], prices=[])["full"]
