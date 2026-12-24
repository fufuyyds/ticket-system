"""手动更正订单号须隔离活动、代理、批次，并保留真实执行事实。"""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src import api
from src.platform import xianyu
from src.public_state_repository import JsonPublicTaskRepository
from src.read_cache import ReadSnapshotCache
from src.store import Store

NEW = "3316528560039024990"


def request(user_id=7, role="super_admin"):
    return SimpleNamespace(state=SimpleNamespace(admin_user={"id": user_id, "username": "测试", "role": role}))


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    monkeypatch.setenv("TICKET_STATE_BACKEND", "file")
    store = Store(str(tmp_path / "audit.db"))
    tasks = JsonPublicTaskRepository(str(tmp_path / "tasks.json"))
    market = xianyu.XianyuRepository(str(tmp_path / "market.db"), secret=b"t" * 32)
    monkeypatch.setattr(api, "_store", store)
    monkeypatch.setattr(api, "PUBLIC_TASKS_PATH", tasks.path)
    monkeypatch.setattr(api, "_read_cache", ReadSnapshotCache())
    monkeypatch.setattr(xianyu, "_repository_for", lambda _user: market)
    operations = []
    monkeypatch.setattr(xianyu, "_record_admin_operation", lambda *args, **kwargs: operations.append((args, kwargs)))
    attempts = []
    for task_id, project_id, owner_id, deadline in [("first", 1001, 7, 200), ("redundant", 1001, 7, 200), ("older", 1001, 7, 100), ("other-event", 1002, 7, 200), ("other-owner", 1001, 8, 200)]:
        task = {"task_id": task_id, "project_id": project_id, "owner_admin_id": owner_id, "deadline": deadline, "xianyu_order_id": "zch", "job_id": task_id, "worker_id": task_id, "status": "running", "created_at": 50, "updated_at": 70, "assign_body": {"xianyu_order_id": "zch"}}
        tasks.upsert(task)
        store.record_application(task)
        attempts.append({"job_id": task_id, "worker_id": task_id, "owner_admin_id": owner_id, "result_success": task_id != "redundant", "order_id": f"ticket-{task_id}"})
        store.conn.execute(
            "INSERT INTO attempts (job_id,task_id,worker_id,owner_admin_id,project_id,created_at,started_at) VALUES (?,?,?,?,?,?,?)",
            (task_id, task_id, task_id, owner_id, project_id, 50, 80),
        )
        store.conn.execute(
            "INSERT INTO results (job_id,worker_id,success,order_id,ts) VALUES (?,?,?,?,?)",
            (task_id, task_id, int(task_id != "redundant"), f"ticket-{task_id}", 90),
        )
    store.conn.commit()
    def audit(_user, **_kwargs):
        return api._read_cache.get(("audit_snapshot", "correction-test"), lambda: {"applications": store.get_audit_applications(), "results": deepcopy(attempts)}, ttl=100)
    monkeypatch.setattr(xianyu, "_audit_snapshot_for_user", audit)
    yield SimpleNamespace(store=store, tasks=tasks, market=market, operations=operations, audit=audit, attempts=attempts)
    store.close()


def correct(**changes):
    return {"old_order_id": "zch", "new_order_id": NEW, "project_id": 1001, "owner_admin_id": 7, "deadline": 200, **changes}


def test_edit_updates_only_selected_event_owner_and_batch_and_invalidates_snapshot(scenario):
    before = {row["task_id"]: row for row in scenario.tasks.snapshot()}
    scenario.audit(request())  # 先制造旧快照，保存后必须立即读到新号。
    result = xianyu.xianyu_correct_order_id(correct(), request())
    assert result == {"status": "saved", "order_id": NEW, "updated_applications": 2}
    after = {row["task_id"]: row for row in scenario.tasks.snapshot()}
    for task_id in ["first", "redundant"]:
        expected = deepcopy(before[task_id])
        expected["xianyu_order_id"] = NEW
        expected["assign_body"]["xianyu_order_id"] = NEW
        assert after[task_id] == expected
    for task_id in ["older", "other-event", "other-owner"]:
        assert after[task_id] == before[task_id]
    archived = {row["application_task_id"]: row for row in scenario.audit(request())["applications"]}
    assert archived["first"]["xianyu_order_id"] == NEW
    assert archived["older"]["xianyu_order_id"] == "zch"
    assert scenario.operations[0][0] == ("xianyu_order_id_corrected",)


def test_all_batches_edit_stays_within_one_activity_and_owner(scenario):
    assert xianyu.xianyu_correct_order_id(correct(deadline=None), request())["updated_applications"] == 3
    assert scenario.tasks.find_task("other-event")["xianyu_order_id"] == "zch"


@pytest.mark.parametrize("new_id", ["", "zch", "12345", "１２３４５６７８９０１２", "1" * 25, "3316528560039024x90"])
def test_new_id_validation_never_writes_partial_changes(scenario, new_id):
    before = scenario.tasks.snapshot()
    with pytest.raises(HTTPException) as exc:
        xianyu.xianyu_correct_order_id(correct(new_order_id=new_id), request())
    assert exc.value.status_code == 400
    assert scenario.tasks.snapshot() == before


def test_team_visibility_does_not_grant_editing_other_owners(scenario):
    with pytest.raises(HTTPException) as exc:
        xianyu.xianyu_correct_order_id(correct(owner_admin_id=8), request(role="admin"))
    assert exc.value.status_code == 403
    assert not scenario.operations


def test_nonexistent_or_unsuccessful_scope_cannot_be_changed(scenario):
    scenario.attempts[:] = []
    scenario.store.conn.execute("UPDATE results SET success=0")
    scenario.store.conn.commit()
    for body in [correct(), correct(project_id=9999), correct(deadline=300), correct(old_order_id="not-here")]:
        with pytest.raises(HTTPException) as exc:
            xianyu.xianyu_correct_order_id(body, request())
        assert exc.value.status_code == 404


def test_conflicting_other_owner_id_is_rejected_without_changing_records(scenario):
    scenario.store.record_application({"task_id": "conflicting", "project_id": 9999, "owner_admin_id": 8, "xianyu_order_id": NEW})
    with pytest.raises(HTTPException) as exc:
        xianyu.xianyu_correct_order_id(correct(), request())
    assert exc.value.status_code == 409
    assert scenario.tasks.find_task("first")["xianyu_order_id"] == "zch"


def test_correction_does_not_transfer_old_order_amount_or_manual_evidence(scenario):
    old = "3316528560039024991"
    scenario.store.correct_application_order_ids(["first", "redundant"], "zch", old, 7)
    for task_id in ["first", "redundant"]:
        scenario.tasks.mutate_task(task_id, lambda row: row.update(xianyu_order_id=old))
    scenario.market.save_price({"order_id": old, "amount_cents": 8000})
    scenario.market.save_actual_report(order_id=old, order_owner_admin_id=7, amount_cents=7000, evidence_mime="image/png", evidence_name="凭证", evidence_content=b"proof", note="", reporter_admin_id=7, reporter_name="测试")
    xianyu.xianyu_correct_order_id(correct(old_order_id=old), request())
    assert scenario.market.cached_prices([NEW]) == {}
    assert scenario.market.latest_actual_reports([NEW]) == {}
    assert old in scenario.market.latest_actual_reports([old])


def test_owned_invalid_id_is_authorized_as_a_row_error_in_real_scope(scenario):
    # 不替换授权函数，覆盖原始事故的完整调用链。
    import asyncio
    result = asyncio.run(xianyu.xianyu_order_prices({"order_ids": ["zch"], "cached_only": True}, request()))
    assert result["orders"][0]["error_code"] == "invalid_order_id"
    snapshot = xianyu.xianyu_cached_revenue_snapshot(request())
    assert snapshot["orders"][0]["error_code"] == "invalid_order_id"


def test_stale_archive_edit_is_rejected_without_overwriting_newer_id(scenario):
    scenario.store.correct_application_order_ids(["first"], "zch", NEW, 7)
    with pytest.raises(ValueError):
        scenario.store.correct_application_order_ids(["first", "redundant"], "zch", "3316528560039024992", 7)
    orders = {row["application_task_id"]: row["xianyu_order_id"] for row in scenario.store.get_audit_applications()}
    assert orders["first"] == NEW
    assert orders["redundant"] == "zch"
