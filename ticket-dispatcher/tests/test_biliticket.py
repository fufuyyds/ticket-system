import asyncio
import json
import os
import tarfile
import threading
import time
from types import SimpleNamespace
import pytest
from fastapi import HTTPException

from src import api as api_mod
from src import cloud as cloud_mod
from src.biliticket_order import match_biliticket_order
from src.cloud import AliyunConfig, AliyunEcsClient, _worker_bootstrap_script, local_bootstrap_script
from src.collector import Collector
from src.converters.biliticket import BiliticketConverter
from src.driver import get_driver, list_drivers
from src.driver._parse import parse_target_output
from src.driver.biliticket import (
    BILITICKET_SUCCESS_MARKERS,
    BiliticketDriver,
    clean_terminal_output,
    is_biliticket_success_text,
)
from src.driver.base import RunState
from src.json_store import load_json_file, save_json_file
from src.models import Account, AttemptResult, Buyer, Job
from src.platform import bilibili as bilibili_mod
from src.platform.order_list import main_order_status
from src.store import Store
from src.worker_agent import WorkerAgent
from scripts.build_biliticket_image import builder_package_url


@pytest.fixture(autouse=True)
def _resolve_test_account_owner(monkeypatch):
    """平台状态单测用替身账号，权限层仍按超级管理员请求执行。"""
    monkeypatch.setattr(api_mod, "_account_owner_id", lambda _account_id: 1)


def _job(*, id_bind=2):
    account = Account(
        account_id="bili_42",
        program="bhyg",
        uid=42,
        username="测试账号",
        cookie={
            "sess_data": "sess",
            "bili_jct": "csrf",
            "DedeUserID": "42",
        },
    )
    buyer = Buyer(
        id=7,
        name="测试购票人",
        tel="13800000000",
        personal_id="TEST-ID",
        uid=42,
    )
    return Job.build(
        job_id="job-biliticket",
        worker_id="worker-biliticket",
        program="biliticket",
        task_id="测试票务",
        project_id=1,
        screen_id=2,
        sku_id=3,
        count=1,
        pay_money=9800,
        unit_price=9800,
        deadline=1893456000,
        account=account,
        buyers=[buyer],
        id_bind=id_bind,
        hot_project=True,
        buyer_info="实名说明",
    )


def _admin_request(user_id=1, role="super_admin"):
    return SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": user_id,
        "username": "pytest",
        "role": role,
    }))


def _wait_cloud_releases(collector):
    pool = getattr(collector, "_cloud_release_pool", None)
    if pool is not None:
        pool.shutdown(wait=True)


def test_biliticket_converter_writes_isolated_config(tmp_path):
    BiliticketConverter().convert(_job(), str(tmp_path))
    path = tmp_path / "bili_config.json"
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert payload["cookies"]["SESSDATA"] == "sess"
    assert payload["cookies"]["bili_jct"] == "csrf"
    assert payload["tickets"] == [{
        "priority": 1,
        "project_id": 1,
        "screen_id": 2,
        "screen_name": "场次 2",
        "sku_id": 3,
        "ticket_desc": "票档 3",
        "pay_money": 9800,
        "hot_project": True,
        "buyer_info": "实名说明",
        "sale_open_time": 1893456000.0,
    }]
    assert payload["buyers"][0]["id"] == 7
    assert os.stat(path).st_mode & 0o777 == 0o600


def test_biliticket_rejects_non_realname_ticket(tmp_path):
    with pytest.raises(ValueError, match="仅支持实名非邮寄票"):
        BiliticketConverter().convert(_job(id_bind=0), str(tmp_path))


def test_biliticket_driver_is_registered_separately():
    assert {"bhyg", "biliticket"} <= set(list_drivers())
    assert get_driver("biliticket").program == "biliticket"
    assert get_driver("bhyg").program == "bhyg"


def test_biliticket_terminal_sequences_are_removed():
    line = (
        "\x1b[33m项目地址：\x1b[0m"
        "\x1b[96m\x1b]8;;https://example.test\x1b\\"
        "https://example.test"
        "\x1b]8;;\x1b\\\x1b[0m"
    )
    assert clean_terminal_output(line) == "项目地址：https://example.test"


def test_biliticket_terminal_reset_and_carriage_are_removed():
    assert clean_terminal_output("\x1bc当前版本bili-1.3.1\r") == (
        "当前版本bili-1.3.1"
    )


def test_biliticket_terminal_animation_is_not_expanded_into_fake_lines():
    assert clean_terminal_output("       bili-1.3.1       ") == ""
    assert clean_terminal_output("bili-1.3.1\r\x1b[2K       ") == ""
    assert clean_terminal_output("   当前版本bili-1.3.1   ") == "当前版本bili-1.3.1"


def test_biliticket_real_success_phrase_finishes_and_parses_success():
    text = "2026-07-27 16:47:22.711 【dec028】 啊~肘击成功了~♡~"

    assert is_biliticket_success_text(text)
    assert BiliticketDriver._looks_successful(text)
    result = parse_target_output(
        text,
        0,
        _job(),
        success_keywords=BILITICKET_SUCCESS_MARKERS,
    )
    assert result.success is True


def test_biliticket_waits_until_success_output_is_quiet_before_finishing(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("src.driver.biliticket.time.monotonic", lambda: now[0])
    stopped = []
    proc = SimpleNamespace(pid=123, poll=lambda: None)
    monkeypatch.setattr(
        "src.driver.biliticket.kill_process_tree",
        lambda pids, graceful: stopped.append((pids, graceful)),
    )
    handle = SimpleNamespace(
        proc=proc,
        job=_job(),
        stdout_lines=["啊~肘击成功了~♡~"],
        _lock=threading.Lock(),
        success_seen_at=0.0,
        last_output_at=100.0,
        _reader_done=True,
    )
    driver = object.__new__(BiliticketDriver)

    state, result = driver.poll(handle)
    assert state == RunState.RUNNING
    assert result is None

    # 后续支付提示/二维码仍在输出时，静默计时必须重置，不能从成功首行起算。
    now[0] = 104.9
    handle.stdout_lines.append("请在10分钟内使用微信/支付宝扫描以下终端二维码完成支付:")
    handle.last_output_at = now[0]
    now[0] = 106.0
    state, result = driver.poll(handle)
    assert state == RunState.RUNNING
    assert result is None
    assert stopped == []

    # 连续静默达到阈值后才结束黑盒；订单列表核对发生在 Worker 上报结果之后。
    now[0] = 110.0
    state, result = driver.poll(handle)
    assert state == RunState.DONE
    assert result is not None and result.success is True
    assert result.reason == "ok"
    assert stopped == [([123], True)]


def test_collector_recognizes_raw_success_but_releases_only_after_order_confirmation(
    tmp_path,
    monkeypatch,
):
    class FakeBus:
        def __init__(self):
            self.events = []

        def publish(self, event):
            self.events.append(event)

        def get_job_context(self, *_args):
            return {}

    class DisabledNotifier:
        enabled = False
        on_success = False
        on_failure = False

        @staticmethod
        def wants(_success):
            return False

    bus = FakeBus()
    store = Store(str(tmp_path / "scheduler.db"))
    job = _job()
    store.record_attempt(job)
    released = []
    monkeypatch.setattr(
        cloud_mod,
        "release_cloud_for_job",
        lambda job_id, reason: (
            released.append((job_id, reason))
            or {"released": True, "instance_id": "i-biliticket"}
        ),
    )
    collector = Collector(bus=bus, store=store, notifier=DisabledNotifier())
    event = {
        "type": "worker_log",
        "worker_id": job.worker_id,
        "job_id": job.job_id,
        "task_id": job.task_id,
        "lines": ["2026-07-27 16:47:22.711 【dec028】 啊~肘击成功了~♡~"],
    }

    collector._detect_biliticket_success_log(event)
    collector._detect_biliticket_success_log(event)

    result = store.get_result(job.job_id)
    assert result["success"] == 1
    assert result["reason"] == "ok"
    assert released == []
    assert not any(
        "正在自动释放云服务器" in line
        for published in bus.events
        for line in published.get("lines", [])
    )

    store.mark_attempt_output_complete(job.job_id)
    collector._process_biliticket_order_match(
        job.job_id,
        store.get_attempt(job.job_id),
        {"order_id": "800998877665", "created_at": 1_786_083_104.0},
    )

    _wait_cloud_releases(collector)
    assert released == [(job.job_id, "job_success")]
    assert any(
        "已通过账号订单列表确认 Biliticket 抢票成功" in line
        for published in bus.events
        for line in published.get("lines", [])
    )
    store.close()


def test_biliticket_order_fallback_matches_only_current_valid_order():
    job = _job()
    attempt = {
        "project_id": job.project_id,
        "screen_id": job.screen_id,
        "sku_id": job.sku_id,
        "created_at": job.created_at,
        "deadline": job.deadline,
    }
    valid = {
        "order_id": "800123456789",
        "status": 1,
        "sub_status_name": "待支付",
        "item_id": job.project_id,
        "create_at": int(job.deadline + 1),
        "order_sku": [{
            "item_id": job.project_id,
            "screen_id": job.screen_id,
            "sku_id": job.sku_id,
        }],
    }

    assert match_biliticket_order([valid], attempt)["order_id"] == "800123456789"
    assert match_biliticket_order([{**valid, "status": 4}], attempt) is None
    cancelled = {
        **valid,
        "status": 4,
        "sub_status_name": "已取消",
    }
    assert match_biliticket_order(
        [cancelled],
        {**attempt, "result_ts": job.deadline + 2},
        include_cancelled=True,
    )["order_id"] == "800123456789"
    assert match_biliticket_order(
        [{**cancelled, "create_at": int(job.deadline + 60)}],
        {**attempt, "result_ts": job.deadline + 2},
        include_cancelled=True,
    ) is None
    assert match_biliticket_order(
        [{**valid, "create_at": int(job.created_at - 60)}], attempt
    ) is None
    assert match_biliticket_order(
        [{**valid, "order_sku": [{**valid["order_sku"][0], "sku_id": 999}]}],
        attempt,
    ) is None


def test_audit_order_statuses_group_by_account_and_use_short_cache(monkeypatch):
    account = object()
    account_checks = []
    fetches = []
    request = _admin_request()

    def fake_get_account(account_id):
        account_checks.append(account_id)
        return account

    async def fake_fetch(_account, page, page_size):
        fetches.append((page, page_size))
        return {
            "code": 0,
            "data": {"list": [
                {
                    "order_id": "order-pending",
                    "status": 1,
                    "sub_status_name": "等待付款",
                    "ctime": "2026-08-08 01:02:03",
                },
                {
                    "order_id": "order-complete",
                    "status": 2,
                    "sub_status_name": "交易完成",
                },
            ]},
        }

    monkeypatch.setattr(bilibili_mod, "_get_account", fake_get_account)
    monkeypatch.setattr(bilibili_mod, "fetch_order_list_direct", fake_fetch)
    bilibili_mod._order_status_cache.clear()
    body = {"orders": [
        {"account_id": "bili_42", "order_id": "order-pending"},
        {"account_id": "bili_42", "order_id": "order-complete"},
    ]}

    first = asyncio.run(bilibili_mod.order_statuses(body, request))
    second = asyncio.run(bilibili_mod.order_statuses(body, request))

    assert fetches == [(0, 20)]
    assert account_checks == ["bili_42", "bili_42"]
    assert first["statuses"]["bili_42|order-pending"]["status"] == 1
    assert first["statuses"]["bili_42|order-pending"]["status_text"] == "未支付"
    assert first["statuses"]["bili_42|order-complete"]["status"] == 2
    assert second["statuses"]["bili_42|order-complete"]["status_text"] == "已支付"


def test_order_main_status_uses_only_numeric_status():
    assert main_order_status(1) == {
        "status": 1, "refund_status": 0,
        "status_text": "未支付", "state": "pending",
    }
    assert main_order_status(2) == {
        "status": 2, "refund_status": 0,
        "status_text": "已支付", "state": "completed",
    }
    assert main_order_status(3) == {
        "status": 3, "refund_status": 0,
        "status_text": "已退款", "state": "refunded",
    }
    assert main_order_status(4) == {
        "status": 4, "refund_status": 0,
        "status_text": "已取消", "state": "cancelled",
    }
    assert main_order_status(2, 4) == {
        "status": 2, "refund_status": 4,
        "status_text": "已退款", "state": "refunded",
    }
    assert main_order_status(2, 2) == {
        "status": 2, "refund_status": 2,
        "status_text": "已退款", "state": "refunded",
    }
    for refund_status in (1, 3):
        assert main_order_status(2, refund_status) == {
            "status": 2, "refund_status": refund_status,
            "status_text": "退款中", "state": "refunding",
        }


def test_audit_order_status_semantics_use_main_status_only():
    cancelled = bilibili_mod._audit_order_status({
        "order_id": "cancelled",
        "status": 4,
        "sub_status_name": "已取消",
    }, "bili_42", 100.0)
    refunded = bilibili_mod._audit_order_status({
        "order_id": "refunded",
        "status": 2,
        "refund_status": 4,
        "sub_status_name": "交易完成",
    }, "bili_42", 100.0)

    assert cancelled["state"] == "cancelled"
    assert cancelled["status_text"] == "已取消"
    assert refunded["state"] == "refunded"
    assert refunded["status_text"] == "已退款"


def test_audit_order_statuses_report_missing_and_reject_oversized_batch(monkeypatch):
    monkeypatch.setattr(bilibili_mod, "_get_account", lambda *_args: object())

    async def empty_orders(*_args):
        return {"code": 0, "data": {"list": []}}

    monkeypatch.setattr(bilibili_mod, "fetch_order_list_direct", empty_orders)
    bilibili_mod._order_status_cache.clear()
    result = asyncio.run(bilibili_mod.order_statuses({
        "orders": [{"account_id": "bili_42", "order_id": "missing"}],
        "force": True,
    }, _admin_request()))

    assert result["statuses"]["bili_42|missing"]["found"] is False
    assert result["statuses"]["bili_42|missing"]["status_text"] == "近期订单中未找到"

    with pytest.raises(HTTPException) as exc:
        asyncio.run(bilibili_mod.order_statuses({
            "orders": [
                {"account_id": "bili_42", "order_id": str(index)}
                for index in range(51)
            ],
        }, _admin_request()))
    assert exc.value.status_code == 400


def test_audit_order_statuses_use_exact_detail_for_deleted_order(
    tmp_path, monkeypatch
):
    store = Store(str(tmp_path / "deleted-order.db"))
    job = _job()
    store.record_attempt(job)
    store.record_result(AttemptResult(
        job_id=job.job_id,
        task_id=job.task_id,
        worker_id=job.worker_id,
        success=True,
        order_id="8001400984638343",
        reason="ok",
        ts=1_786_082_657.0,
    ))
    monkeypatch.setattr(bilibili_mod, "_order_status_store", lambda: store)
    monkeypatch.setattr(bilibili_mod, "_get_account", lambda *_args: object())

    async def empty_recent_orders(*_args):
        return {"code": 0, "data": {"list": []}}

    async def deleted_order_detail(_account, order_id):
        assert order_id == "8001400984638343"
        return {
            "code": 0,
            "data": {
                "order_id": order_id,
                "status": 4,
                "status_name": "已取消",
                "sub_status_name": "已取消",
                "ctime": "2026/08/07 14:10:36",
                "delete_flag": 1,
            },
        }

    monkeypatch.setattr(
        bilibili_mod,
        "fetch_order_list_direct",
        empty_recent_orders,
    )
    monkeypatch.setattr(
        bilibili_mod,
        "fetch_order_info",
        deleted_order_detail,
    )
    bilibili_mod._order_status_cache.clear()

    result = asyncio.run(bilibili_mod.order_statuses({
        "orders": [{
            "account_id": "bili_42",
            "order_id": "8001400984638343",
        }],
        "force": True,
    }, _admin_request()))

    status = result["statuses"]["bili_42|8001400984638343"]
    assert status["found"] is True
    assert status["status_text"] == "已取消"
    assert status["state"] == "cancelled"
    assert status["ctime"] == "2026/08/07 14:10:36"
    assert "stale" not in status
    assert store.get_result(job.job_id)["order_created_at"] == pytest.approx(
        1_786_083_036.0
    )
    store.close()


def test_audit_order_status_cache_does_not_turn_new_target_into_false_missing(monkeypatch):
    monkeypatch.setattr(bilibili_mod, "_get_account", lambda *_args: object())
    fetches = []

    async def changing_orders(_account, page, page_size):
        fetches.append((page, page_size))
        order_id = "order-a" if len(fetches) == 1 else "order-b"
        return {
            "code": 0,
            "data": {"list": [{"order_id": order_id, "status": 2}]},
        }

    monkeypatch.setattr(bilibili_mod, "fetch_order_list_direct", changing_orders)
    bilibili_mod._order_status_cache.clear()

    first = asyncio.run(bilibili_mod.order_statuses({
        "orders": [{"account_id": "bili_42", "order_id": "order-a"}],
    }, _admin_request()))
    second = asyncio.run(bilibili_mod.order_statuses({
        "orders": [{"account_id": "bili_42", "order_id": "order-b"}],
    }, _admin_request()))

    assert first["statuses"]["bili_42|order-a"]["found"] is True
    assert second["statuses"]["bili_42|order-b"]["found"] is True
    assert fetches == [(0, 20), (0, 20)]


def test_audit_order_statuses_search_beyond_three_pages(monkeypatch):
    monkeypatch.setattr(bilibili_mod, "_get_account", lambda *_args: object())
    fetches = []

    async def paged_orders(_account, page, page_size):
        fetches.append((page, page_size))
        if page == 3:
            orders = [{"order_id": "older-target", "status": 4}]
        else:
            orders = [
                {"order_id": f"page-{page}-{index}", "status": 2}
                for index in range(page_size)
            ]
        return {"code": 0, "data": {"list": orders}}

    monkeypatch.setattr(bilibili_mod, "fetch_order_list_direct", paged_orders)
    bilibili_mod._order_status_cache.clear()
    result = asyncio.run(bilibili_mod.order_statuses({
        "orders": [{"account_id": "bili_42", "order_id": "older-target"}],
        "force": True,
    }, _admin_request()))

    assert result["statuses"]["bili_42|older-target"]["found"] is True
    assert fetches == [(0, 20), (1, 20), (2, 20), (3, 20)]


def test_audit_order_statuses_retry_platform_rate_limit(monkeypatch):
    monkeypatch.setattr(bilibili_mod, "_get_account", lambda *_args: object())
    attempts = []

    async def rate_limited_then_ok(_account, page, _page_size):
        attempts.append(page)
        if len(attempts) == 1:
            return {"code": 412, "message": "请慢一点", "data": None}
        return {
            "code": 0,
            "data": {"list": [{"order_id": "target", "status": 2}]},
        }

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(bilibili_mod, "fetch_order_list_direct", rate_limited_then_ok)
    monkeypatch.setattr(bilibili_mod.asyncio, "sleep", no_wait)
    bilibili_mod._order_status_cache.clear()
    result = asyncio.run(bilibili_mod.order_statuses({
        "orders": [{"account_id": "bili_42", "order_id": "target"}],
        "force": True,
    }, _admin_request()))

    assert result["statuses"]["bili_42|target"]["found"] is True
    assert attempts == [0, 0]


def test_audit_order_statuses_explain_expired_login(monkeypatch):
    monkeypatch.setattr(bilibili_mod, "_get_account", lambda *_args: object())

    async def login_failed(*_args):
        return {"code": 2, "message": "登录失败", "data": None}

    monkeypatch.setattr(bilibili_mod, "fetch_order_list_direct", login_failed)
    bilibili_mod._order_status_cache.clear()
    result = asyncio.run(bilibili_mod.order_statuses({
        "orders": [{"account_id": "bili_42", "order_id": "target"}],
        "force": True,
    }, _admin_request()))

    status = result["statuses"]["bili_42|target"]
    assert status["found"] is False
    assert status["error"] == "账号登录已失效，请重新登录"


def test_audit_order_statuses_keep_last_detected_state_when_login_expires(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(bilibili_mod, "_get_account", lambda *_args: object())
    store = Store(str(tmp_path / "status-history.db"))
    monkeypatch.setattr(bilibili_mod, "_order_status_store", lambda: store)
    responses = [
        {
            "code": 0,
            "data": {"list": [{
                "order_id": "target",
                "status": 3,
                "sub_status_name": "已退款",
            }]},
        },
        {"code": 2, "message": "登录失败", "data": None},
    ]

    async def detected_then_login_failed(*_args):
        return responses.pop(0)

    monkeypatch.setattr(
        bilibili_mod,
        "fetch_order_list_direct",
        detected_then_login_failed,
    )
    bilibili_mod._order_status_cache.clear()
    body = {
        "orders": [{"account_id": "bili_42", "order_id": "target"}],
        "force": True,
    }

    first = asyncio.run(bilibili_mod.order_statuses(body, _admin_request()))
    # 模拟服务重启后进程缓存丢失，只剩持久化的最后检测状态。
    bilibili_mod._order_status_cache.clear()
    second = asyncio.run(bilibili_mod.order_statuses(body, _admin_request()))

    assert first["statuses"]["bili_42|target"]["status_text"] == "已退款"
    assert second["statuses"]["bili_42|target"]["status_text"] == "已退款"
    assert second["statuses"]["bili_42|target"]["stale"] is True
    assert second["statuses"]["bili_42|target"]["refresh_error"] == "账号登录已失效，请重新登录"
    store.close()


def test_audit_order_statuses_keep_history_when_recent_list_no_longer_contains_order(
    tmp_path, monkeypatch
):
    store = Store(str(tmp_path / "status-history.db"))
    store.record_order_statuses([{
        "account_id": "bili_42",
        "order_id": "older-order",
        "status": 4,
        "status_text": "已取消",
        "state": "cancelled",
        "refreshed_at": 100.0,
    }])
    monkeypatch.setattr(bilibili_mod, "_order_status_store", lambda: store)
    monkeypatch.setattr(bilibili_mod, "_get_account", lambda *_args: object())

    async def empty_recent_orders(*_args):
        return {"code": 0, "data": {"list": []}}

    monkeypatch.setattr(
        bilibili_mod,
        "fetch_order_list_direct",
        empty_recent_orders,
    )
    bilibili_mod._order_status_cache.clear()
    result = asyncio.run(bilibili_mod.order_statuses({
        "orders": [{
            "account_id": "bili_42",
            "order_id": "older-order",
        }],
        "force": True,
    }, _admin_request()))

    status = result["statuses"]["bili_42|older-order"]
    assert status["status_text"] == "已取消"
    assert status["stale"] is True
    assert status["refresh_error"] == "近期订单中未找到"
    store.close()


def test_audit_order_statuses_do_not_present_order_creation_as_platform_status(
    tmp_path, monkeypatch
):
    store = Store(str(tmp_path / "status-history.db"))
    job = _job()
    store.record_attempt(job)
    store.record_result(AttemptResult(
        job_id=job.job_id,
        task_id=job.task_id,
        worker_id=job.worker_id,
        success=True,
        order_id="target",
        reason="ok",
        ts=100.0,
    ))
    monkeypatch.setattr(bilibili_mod, "_order_status_store", lambda: store)
    monkeypatch.setattr(bilibili_mod, "_get_account", lambda *_args: object())

    async def login_failed(*_args):
        return {"code": 2, "message": "登录失败", "data": None}

    monkeypatch.setattr(bilibili_mod, "fetch_order_list_direct", login_failed)
    bilibili_mod._order_status_cache.clear()
    result = asyncio.run(bilibili_mod.order_statuses({
        "orders": [{"account_id": "bili_42", "order_id": "target"}],
        "force": True,
    }, _admin_request()))

    status = result["statuses"]["bili_42|target"]
    assert status["found"] is False
    assert status["error"] == "账号登录已失效，请重新登录"
    assert "status_text" not in status
    store.close()


def test_collector_order_fallback_releases_biliticket_cloud(tmp_path, monkeypatch):
    class FakeBus:
        def __init__(self):
            self.events = []

        def publish(self, event):
            self.events.append(event)

        def get_job_context(self, *_args):
            return {}

    class DisabledNotifier:
        enabled = False
        on_success = False
        on_failure = False

        @staticmethod
        def wants(_success):
            return False

    bus = FakeBus()
    store = Store(str(tmp_path / "scheduler.db"))
    job = _job()
    store.record_attempt(job)
    released = []
    monkeypatch.setattr(
        cloud_mod,
        "release_cloud_for_job",
        lambda job_id, reason: (
            released.append((job_id, reason))
            or {"released": True, "instance_id": "i-order-fallback"}
        ),
    )
    collector = Collector(bus=bus, store=store, notifier=DisabledNotifier())
    store.mark_attempt_output_complete(job.job_id)

    collector._process_biliticket_order_match(
        job.job_id,
        store.get_attempt(job.job_id),
        {
            "order_id": "800987654321",
            "created_at": 1_786_083_104.0,
            "status": 2,
            "status_text": "交易完成",
            "ctime": "2026-08-07 14:11:44",
        },
    )

    _wait_cloud_releases(collector)
    result = store.get_result(job.job_id)
    assert result["success"] == 1
    assert result["order_id"] == "800987654321"
    assert result["order_created_at"] == 1_786_083_104.0
    assert result["detail"] == "confirmed_by_bilibili_order_list"
    status = store.get_order_statuses(job.account["account_id"], {result["order_id"]})[
        result["order_id"]
    ]
    assert status["state"] == "completed"
    assert status["status_text"] == "已支付"
    assert released == [(job.job_id, "job_success")]
    collector._biliticket_order_pool.shutdown(wait=False, cancel_futures=True)
    store.close()


def test_collector_gives_raw_worker_log_priority_before_order_fallback_release(
    tmp_path,
    monkeypatch,
):
    now = [1_786_083_110.0]
    monkeypatch.setattr("src.collector.time.time", lambda: now[0])

    class FakeBus:
        def __init__(self):
            self.events = []

        def publish(self, event):
            self.events.append(event)

        def get_job_context(self, *_args):
            return {}

        def list_workers(self):
            return {
                "worker-biliticket": {
                    "worker_id": "worker-biliticket",
                    "status": "busy",
                    "current_job_id": "job-biliticket",
                },
            }

    class DisabledNotifier:
        @staticmethod
        def wants(_success):
            return False

    bus = FakeBus()
    store = Store(str(tmp_path / "scheduler.db"))
    job = _job()
    store.record_attempt(job)
    released = []
    monkeypatch.setattr(
        cloud_mod,
        "release_cloud_for_job",
        lambda job_id, reason: (
            released.append((job_id, reason))
            or {"released": True, "instance_id": "i-after-raw-grace"}
        ),
    )
    collector = Collector(bus=bus, store=store, notifier=DisabledNotifier())
    store.mark_attempt_output_complete(job.job_id)
    match = {
        "order_id": "800987654321",
        "created_at": 1_786_083_104.0,
        "status": 2,
    }

    collector._process_biliticket_order_match(
        job.job_id,
        store.get_attempt(job.job_id),
        match,
    )

    assert store.get_result(job.job_id) is None
    assert released == []
    assert job.job_id in collector._biliticket_order_confirmed

    # 无论等待多久，只要黑盒仍在运行，就不得越过原始日志直接兜底释放。
    now[0] += 31_000.0
    collector._flush_biliticket_order_confirmed()
    assert store.get_result(job.job_id) is None
    assert released == []

    bus.list_workers = lambda: {
        "worker-biliticket": {
            "worker_id": "worker-biliticket",
            "status": "idle",
            "current_job_id": "",
        },
    }
    collector._flush_biliticket_order_confirmed()
    _wait_cloud_releases(collector)
    assert store.get_result(job.job_id)["order_id"] == "800987654321"
    assert released == [(job.job_id, "job_success")]
    collector._biliticket_order_pool.shutdown(wait=False, cancel_futures=True)
    store.close()


def test_collector_confirms_order_when_worker_stays_busy_and_output_event_is_lost(
    tmp_path,
    monkeypatch,
):
    now = [1_786_273_232.0]
    monkeypatch.setattr("src.collector.time.time", lambda: now[0])

    class FakeBus:
        def __init__(self):
            self.events = []

        def publish(self, _event):
            self.events.append(_event)
            return None

        def get_job_context(self, *_args):
            return {}

        def list_workers(self):
            return {
                "worker-biliticket": {
                    "worker_id": "worker-biliticket",
                    "program": "biliticket",
                    "status": "busy",
                    "current_job_id": "job-biliticket",
                },
            }

    class DisabledNotifier:
        @staticmethod
        def wants(_success):
            return False

    store = Store(str(tmp_path / "scheduler.db"))
    job = _job()
    store.record_attempt(job)
    bus = FakeBus()
    released = []
    monkeypatch.setattr(
        cloud_mod,
        "release_cloud_for_job",
        lambda job_id, reason: (
            released.append((job_id, reason))
            or {"released": True, "instance_id": "i-stuck-heartbeat"}
        ),
    )
    monkeypatch.setattr(
        "src.biliticket_order.verify_biliticket_order",
        lambda *_args, **_kwargs: {
            "order_id": "8001402586391093",
            "created_at": 1_786_273_225.0,
            "status": 2,
            "refund_status": 0,
            "ctime": "2026-08-09 19:00:25",
        },
    )
    collector = Collector(bus=bus, store=store, notifier=DisabledNotifier())
    collector._process_result(AttemptResult(
        job_id=job.job_id,
        task_id=job.task_id,
        worker_id=job.worker_id,
        success=True,
        reason="ok",
        buyers_secured=job.buyer_ids,
        ts=now[0],
    ))

    # Worker 仍显示忙碌时也应先查询真实订单，但宽限期内不得提前释放。
    collector._schedule_biliticket_order_checks()
    assert job.job_id in collector._biliticket_order_futures
    collector._biliticket_order_futures[job.job_id].result(timeout=2)
    collector._poll_biliticket_order_checks()
    assert job.job_id in collector._biliticket_order_confirmed
    assert store.get_result(job.job_id)["order_id"] == ""
    assert released == []

    # 即使心跳永久卡在 busy 且 output_complete 丢失，严格匹配证据也必须落库。
    now[0] += 16.0
    collector._flush_biliticket_order_confirmed()
    _wait_cloud_releases(collector)
    assert store.get_result(job.job_id)["order_id"] == "8001402586391093"
    assert released == [(job.job_id, "job_success")]
    collector._biliticket_order_pool.shutdown(wait=False, cancel_futures=True)
    store.close()


def test_collector_recovers_order_when_output_complete_event_is_lost(
    tmp_path,
    monkeypatch,
):
    """Worker 已消失时不能因漏收 output_complete 永久丢失真实订单号。"""
    class FakeBus:
        def __init__(self):
            self.events = []

        def publish(self, event):
            self.events.append(event)

        def get_job_context(self, *_args):
            return {}

        def list_workers(self):
            return {}

    class DisabledNotifier:
        @staticmethod
        def wants(_success):
            return False

    now = [1_786_273_232.0]
    monkeypatch.setattr("src.collector.time.time", lambda: now[0])
    monkeypatch.setattr(
        "src.biliticket_order.verify_biliticket_order",
        lambda *_args, **_kwargs: {
            "order_id": "8001402586391093",
            "created_at": 1_786_273_225.0,
            "status": 2,
            "refund_status": 0,
            "ctime": "2026-08-09 19:00:25",
        },
    )

    bus = FakeBus()
    store = Store(str(tmp_path / "scheduler.db"))
    job = _job()
    store.record_attempt(job)
    collector = Collector(bus=bus, store=store, notifier=DisabledNotifier())
    collector._process_result(AttemptResult(
        job_id=job.job_id,
        task_id=job.task_id,
        worker_id=job.worker_id,
        success=True,
        order_id="",
        reason="ok",
        buyers_secured=job.buyer_ids,
        ts=now[0],
    ))

    # 立即查询并暂存严格匹配证据，但短宽限期内不提前落库或释放。
    collector._schedule_biliticket_order_checks()
    assert job.job_id in collector._biliticket_order_futures
    collector._biliticket_order_futures[job.job_id].result(timeout=2)
    collector._poll_biliticket_order_checks()
    assert job.job_id in collector._biliticket_order_confirmed
    assert store.get_result(job.job_id)["order_id"] == ""

    # Worker 已不在线且宽限期结束，即使 output_complete 事件丢失也必须补单。
    now[0] += 16.0
    collector._flush_biliticket_order_confirmed()

    result = store.get_result(job.job_id)
    assert result["order_id"] == "8001402586391093"
    assert result["order_created_at"] == 1_786_273_225.0
    assert store.get_attempt(job.job_id)["output_completed_at"] is None
    collector._biliticket_order_pool.shutdown(wait=False, cancel_futures=True)
    store.close()


def test_collector_restart_requeues_recent_unresolved_biliticket_result(
    tmp_path,
    monkeypatch,
):
    """服务重启后应重新接管15分钟以前、24小时以内的空订单号结果。"""
    class FakeBus:
        def publish(self, _event):
            return None

        def get_job_context(self, *_args):
            return {}

        def list_workers(self):
            return {}

    class DisabledNotifier:
        @staticmethod
        def wants(_success):
            return False

    now = 1_786_280_000.0
    monkeypatch.setattr("src.collector.time.time", lambda: now)
    store = Store(str(tmp_path / "scheduler.db"))
    job = _job()
    store.record_attempt(job)
    store.record_result(AttemptResult(
        job_id=job.job_id,
        task_id=job.task_id,
        worker_id=job.worker_id,
        success=True,
        order_id="",
        reason="ok",
        buyers_secured=job.buyer_ids,
        ts=now - 3600,
    ))

    collector = Collector(bus=FakeBus(), store=store, notifier=DisabledNotifier())

    assert collector._biliticket_order_pending[job.job_id] == (
        now + 15 * 60
    )
    collector._biliticket_order_pool.shutdown(wait=False, cancel_futures=True)
    store.close()


def test_collector_enriches_success_without_order_id_after_worker_is_idle(
    tmp_path,
    monkeypatch,
):
    class FakeBus:
        def __init__(self):
            self.events = []

        def publish(self, event):
            self.events.append(event)

        def get_job_context(self, *_args):
            return {}

        def list_workers(self):
            return {}

    class RecordingNotifier:
        def __init__(self):
            self.sent = []

        @staticmethod
        def wants(_success):
            return True

        def notify_result(self, result, context):
            self.sent.append((result.order_id, context.get("program")))
            return True

    bus = FakeBus()
    store = Store(str(tmp_path / "scheduler.db"))
    job = _job()
    store.record_attempt(job)
    released = []
    monkeypatch.setattr(
        cloud_mod,
        "release_cloud_for_job",
        lambda job_id, reason: (
            released.append((job_id, reason))
            or {"released": True, "instance_id": "i-order-enrichment"}
        ),
    )
    notifier = RecordingNotifier()
    collector = Collector(bus=bus, store=store, notifier=notifier)

    collector._process_result(AttemptResult(
        job_id=job.job_id,
        task_id=job.task_id,
        worker_id=job.worker_id,
        success=True,
        order_id="",
        reason="ok",
        buyers_secured=job.buyer_ids,
    ))

    assert job.job_id in collector._biliticket_order_pending
    assert released == []
    assert notifier.sent == []
    store.mark_attempt_output_complete(job.job_id)

    collector._process_biliticket_order_match(
        job.job_id,
        store.get_attempt(job.job_id),
        {"order_id": "800112233445", "created_at": 1_786_083_104.0},
    )

    _wait_cloud_releases(collector)
    result = store.get_result(job.job_id)
    assert result["success"] == 1
    assert result["order_id"] == "800112233445"
    assert result["order_created_at"] == 1_786_083_104.0
    assert job.job_id not in collector._biliticket_order_pending
    assert released == [(job.job_id, "job_success")]
    assert notifier.sent == [("800112233445", "biliticket")]
    assert any(
        event.get("type") == "job_result"
        and event.get("order_id") == "800112233445"
        for event in bus.events
    )
    collector._biliticket_order_pool.shutdown(wait=False, cancel_futures=True)
    store.close()


def test_biliticket_order_confirmation_log_is_persisted_before_cloud_release(
    tmp_path,
    monkeypatch,
):
    class FakeBus:
        def __init__(self):
            self.events = []

        def publish(self, event):
            self.events.append(event)

        def get_job_context(self, *_args):
            return {}

        def list_workers(self):
            return {}

    class DisabledNotifier:
        @staticmethod
        def wants(_success):
            return False

    bus = FakeBus()
    store = Store(str(tmp_path / "scheduler.db"))
    job = _job()
    store.record_attempt(job)
    release_observations = []

    def release_after_persist(job_id, reason):
        lines = [row["line"] for row in store.get_worker_logs(job.worker_id, 20)]
        release_observations.append((job_id, reason, lines))
        return {"released": True, "instance_id": "i-after-confirmation-log"}

    monkeypatch.setattr(cloud_mod, "release_cloud_for_job", release_after_persist)
    collector = Collector(bus=bus, store=store, notifier=DisabledNotifier())
    store.mark_attempt_output_complete(job.job_id)

    collector._process_biliticket_order_match(
        job.job_id,
        store.get_attempt(job.job_id),
        {"order_id": "800998877665", "created_at": 1_786_083_104.0},
    )

    _wait_cloud_releases(collector)
    assert len(release_observations) == 1
    assert any(
        "已通过账号订单列表确认 Biliticket 抢票成功" in line
        for line in release_observations[0][2]
    )
    collector._biliticket_order_pool.shutdown(wait=False, cancel_futures=True)
    store.close()


def test_biliticket_order_check_burst_uses_six_workers_and_bounded_queue(
    tmp_path,
    monkeypatch,
):
    class FakeBus:
        @staticmethod
        def publish(_event):
            return None

        @staticmethod
        def get_job_context(*_args):
            return {}

        @staticmethod
        def list_workers():
            return {}

    class DisabledNotifier:
        @staticmethod
        def wants(_success):
            return False

    gate = threading.Event()
    six_started = threading.Event()
    lock = threading.Lock()
    active = 0
    peak = 0
    started = 0

    def slow_verify(_attempt, _include_cancelled):
        nonlocal active, peak, started
        with lock:
            active += 1
            started += 1
            peak = max(peak, active)
            if started >= 6:
                six_started.set()
        gate.wait(timeout=2)
        with lock:
            active -= 1
        return None

    monkeypatch.setattr(
        "src.biliticket_order.verify_biliticket_order",
        slow_verify,
    )
    store = Store(str(tmp_path / "scheduler.db"))
    collector = Collector(bus=FakeBus(), store=store, notifier=DisabledNotifier())
    base_job = _job()
    now = time.time()
    for index in range(40):
        job = base_job.model_copy(update={
            "job_id": f"job-burst-{index}",
            "worker_id": f"worker-burst-{index}",
        })
        store.record_attempt(job)
        store.record_result(AttemptResult(
            job_id=job.job_id,
            task_id=job.task_id,
            worker_id=job.worker_id,
            success=True,
            reason="ok",
        ))
        store.mark_attempt_output_complete(job.job_id)
        collector._biliticket_order_pending[job.job_id] = now + 900

    try:
        collector._schedule_biliticket_order_checks()
        assert six_started.wait(timeout=1)
        assert peak == 6
        assert len(collector._biliticket_order_futures) == 12
    finally:
        gate.set()
        collector._biliticket_order_pool.shutdown(wait=True, cancel_futures=True)
        store.close()


def test_biliticket_cloud_release_does_not_block_order_confirmation(
    tmp_path,
    monkeypatch,
):
    class FakeBus:
        def __init__(self):
            self.events = []

        def publish(self, event):
            self.events.append(event)

        @staticmethod
        def get_job_context(*_args):
            return {}

        @staticmethod
        def list_workers():
            return {}

    class DisabledNotifier:
        @staticmethod
        def wants(_success):
            return False

    release_started = threading.Event()
    release_gate = threading.Event()

    def slow_release(_job_id, reason):
        assert reason == "job_success"
        release_started.set()
        release_gate.wait(timeout=2)
        return {"released": True, "instance_id": "i-slow-release"}

    monkeypatch.setattr(cloud_mod, "release_cloud_for_job", slow_release)
    store = Store(str(tmp_path / "scheduler.db"))
    job = _job()
    store.record_attempt(job)
    store.mark_attempt_output_complete(job.job_id)
    collector = Collector(bus=FakeBus(), store=store, notifier=DisabledNotifier())
    confirmation_returned = threading.Event()

    thread = threading.Thread(
        target=lambda: (
            collector._process_biliticket_order_match(
                job.job_id,
                store.get_attempt(job.job_id),
                {"order_id": "800123456789", "created_at": time.time()},
            ),
            confirmation_returned.set(),
        ),
    )
    thread.start()
    try:
        assert release_started.wait(timeout=1)
        assert confirmation_returned.wait(timeout=0.2)
        assert store.get_result(job.job_id)["order_id"] == "800123456789"
    finally:
        release_gate.set()
        thread.join(timeout=2)
        pool = getattr(collector, "_cloud_release_pool", None)
        if pool is not None:
            pool.shutdown(wait=True)
        collector._biliticket_order_pool.shutdown(wait=False, cancel_futures=True)
        store.close()


def test_success_cloud_release_pool_is_bounded_to_three_workers(
    tmp_path,
    monkeypatch,
):
    class FakeBus:
        @staticmethod
        def publish(_event):
            return None

    class DisabledNotifier:
        @staticmethod
        def wants(_success):
            return False

    gate = threading.Event()
    three_started = threading.Event()
    lock = threading.Lock()
    active = 0
    peak = 0
    completed = 0

    def slow_release(_job_id, reason):
        nonlocal active, peak, completed
        assert reason == "job_success"
        with lock:
            active += 1
            peak = max(peak, active)
            if peak >= 3:
                three_started.set()
        gate.wait(timeout=2)
        with lock:
            active -= 1
            completed += 1
        return {"released": False, "reason": "test"}

    monkeypatch.setattr(cloud_mod, "release_cloud_for_job", slow_release)
    store = Store(str(tmp_path / "scheduler.db"))
    collector = Collector(bus=FakeBus(), store=store, notifier=DisabledNotifier())
    for index in range(10):
        collector._release_cloud_after_success(AttemptResult(
            job_id=f"job-release-{index}",
            task_id="test",
            worker_id=f"worker-release-{index}",
            success=True,
            order_id=f"800000000{index:02d}",
            reason="ok",
        ))

    try:
        assert three_started.wait(timeout=1)
        assert peak == 3
    finally:
        gate.set()
        collector._cloud_release_pool.shutdown(wait=True)
        collector._biliticket_order_pool.shutdown(wait=False, cancel_futures=True)
        store.close()
    assert completed == 10


def test_worker_publishes_final_raw_logs_before_output_complete_and_result():
    job = _job()
    result = AttemptResult(
        job_id=job.job_id,
        task_id=job.task_id,
        worker_id=job.worker_id,
        success=True,
        reason="ok",
    )

    class RecordingBus:
        def __init__(self):
            self.actions = []

        def publish(self, event):
            self.actions.append(("publish", event))

        def push_result(self, pushed):
            self.actions.append(("result", pushed))

        def heartbeat(self, worker_id, status):
            self.actions.append(("heartbeat", {"worker_id": worker_id, **status}))

    class CompletedExecutor:
        max_slots = 1
        busy_slots = 0

        @staticmethod
        def tick():
            return [(job, result)], [(job, ["二维码最后一行"])]

    bus = RecordingBus()
    agent = WorkerAgent(job.worker_id, bus, program="biliticket")
    agent.executor = CompletedExecutor()
    agent._current_job_id = job.job_id
    agent._current_task_id = job.task_id
    agent._current = {"job_id": job.job_id}

    agent._poll_results()

    kinds = [
        (action, payload.get("type") if isinstance(payload, dict) else "")
        for action, payload in bus.actions
    ]
    assert kinds[:4] == [
        ("publish", "worker_log"),
        ("publish", "job_output_complete"),
        ("result", ""),
        ("heartbeat", None),
    ]


def test_collector_persists_final_raw_log_before_output_complete_marker(tmp_path):
    job = _job()

    class EventBus:
        @staticmethod
        def events_since(_seq, n=200):
            assert n == 200
            return [
                {
                    "seq": 1,
                    "ts": 101.0,
                    "type": "worker_log",
                    "worker_id": job.worker_id,
                    "job_id": job.job_id,
                    "task_id": job.task_id,
                    "lines": ["二维码最后一行"],
                },
                {
                    "seq": 2,
                    "ts": 102.0,
                    "type": "job_output_complete",
                    "worker_id": job.worker_id,
                    "job_id": job.job_id,
                    "task_id": job.task_id,
                },
            ]

    class DisabledNotifier:
        @staticmethod
        def wants(_success):
            return False

    store = Store(str(tmp_path / "scheduler.db"))
    store.record_attempt(job)
    collector = Collector(bus=EventBus(), store=store, notifier=DisabledNotifier())

    collector._drain_worker_events()

    assert [row["line"] for row in store.get_worker_logs(job.worker_id, 10)] == [
        "二维码最后一行"
    ]
    assert store.get_attempt(job.job_id)["output_completed_at"] == 102.0
    assert collector._last_event_seq == 2
    collector._biliticket_order_pool.shutdown(wait=False, cancel_futures=True)
    store.close()


def test_admin_can_select_program_before_server_creation(tmp_path, monkeypatch):
    path = tmp_path / "public_tasks.json"
    save_json_file(str(path), [{
        "task_id": "utask-tool",
        "status": "pending_review",
        "program": "bhyg",
        "id_bind": 2,
        "assign_body": {
            "program": "bhyg",
            "account_id": "bili_42",
            "project_id": 1,
            "screen_id": 2,
            "sku_id": 3,
        },
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_bus", None)

    response = api_mod.admin_set_public_task_program(
        "utask-tool",
        {"program": "biliticket"},
    )
    saved = load_json_file(str(path), [])[0]

    assert response["task"]["program"] == "biliticket"
    assert saved["program"] == "biliticket"
    assert saved["assign_body"]["program"] == "biliticket"


def test_admin_cannot_select_biliticket_for_non_realname_ticket(tmp_path, monkeypatch):
    path = tmp_path / "public_tasks.json"
    save_json_file(str(path), [{
        "task_id": "utask-contact",
        "status": "pending_review",
        "program": "bhyg",
        "id_bind": 0,
        "assign_body": {"program": "bhyg"},
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_bus", None)

    with pytest.raises(HTTPException) as exc:
        api_mod.admin_set_public_task_program(
            "utask-contact",
            {"program": "biliticket"},
        )
    assert exc.value.status_code == 400


def test_assign_rejects_cross_tool_worker(monkeypatch):
    class FakeBus:
        def list_workers(self):
            return {"worker": {"program": "bhyg"}}

    account = Account(
        account_id="bili_42",
        program="bhyg",
        uid=42,
        username="测试账号",
        cookie={"sess_data": "sess", "bili_jct": "csrf"},
        buyers=[Buyer(id=7, name="测试购票人")],
    )
    monkeypatch.setattr(api_mod, "_bus", FakeBus())
    monkeypatch.setattr(api_mod, "_worker_configs", {})
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr("src.config.load_accounts", lambda: {"bili_42": account})

    with pytest.raises(HTTPException) as exc:
        api_mod.assign_worker("worker", {
            "account_id": "bili_42",
            "buyer_ids": [7],
            "program": "biliticket",
            "project_id": 1,
            "screen_id": 2,
            "sku_id": 3,
            "pay_money": 9800,
            "unit_price": 9800,
            "deadline": 1893456000,
            "id_bind": 2,
        })
    assert exc.value.status_code == 409
    assert "不能接收 biliticket" in exc.value.detail


def test_cloud_bootstrap_uses_selected_program():
    cfg = AliyunConfig(
        access_key_id="test",
        access_key_secret="test",
        redis_host="127.0.0.1",
        bootstrap_url="https://example.test/public/cloud/bootstrap/token.sh",
    )
    script = _worker_bootstrap_script(cfg, "worker-biliticket", "biliticket")

    assert "WORKER_PROGRAM=biliticket" in script
    assert "program=biliticket" in script
    assert "worker_id=worker-biliticket" in script
    assert "urllib.request.urlopen" in script
    assert (
        "BILITICKET_BINARY=/opt/ticket-system/biliticket1.3.1/"
        "analysis/reverse-current/linux/bili.bin"
    ) in script
    assert "WORKER_PROGRAM=bhyg" not in script
    assert "pip install" not in script
    assert "PYTHONPATH=/opt/ticket-system/worker-deps" in script
    assert "ExecStart=/usr/bin/python3 main.py worker" in script

    bhyg_script = _worker_bootstrap_script(cfg, "worker-bhyg", "bhyg")
    assert "WORKER_PROGRAM=bhyg" in bhyg_script
    assert "program=bhyg" in bhyg_script
    assert ".venv/bin/pip install -r requirements.txt" in bhyg_script
    assert ".venv/bin/pip install -r ../BHYG-main/requirements.txt || true" in bhyg_script
    assert "ExecStart=/opt/ticket-system/ticket-dispatcher/.venv/bin/python main.py worker" in bhyg_script


def test_biliticket_custom_image_bootstrap_downloads_latest_worker_source_only():
    cfg = AliyunConfig(
        access_key_id="test",
        access_key_secret="test",
        redis_host="127.0.0.1",
        bootstrap_url="https://example.test/public/cloud/bootstrap/token.sh",
        biliticket_image_id="m-biliticket",
        biliticket_image_runtime_sha256="binary-sha",
    )

    script = _worker_bootstrap_script(cfg, "worker-image", "biliticket")

    assert "BILITICKET_IMAGE_MANIFEST" in script
    assert "binary_sha256=binary-sha" in script
    assert "/public/cloud/bootstrap/" not in script
    assert "/public/cloud/package/" not in script
    assert "/public/cloud/source/token.tar.gz" in script
    assert "apt-get" not in script
    assert "pip install" not in script
    assert "ExecStart=/usr/bin/python3 main.py worker" in script

    bhyg_script = _worker_bootstrap_script(cfg, "worker-bhyg", "bhyg")
    assert "program=bhyg" in bhyg_script
    assert "BILITICKET_IMAGE_MANIFEST" not in bhyg_script


def test_cloud_image_selection_is_isolated_by_program():
    cfg = AliyunConfig(
        access_key_id="test",
        access_key_secret="test",
        image_id="m-bhyg",
        biliticket_image_id="m-biliticket",
    )
    client = AliyunEcsClient(cfg)

    assert client.resolve_image_id("bhyg") == "m-bhyg"
    assert client.resolve_image_id("biliticket") == "m-biliticket"


def test_public_image_selection_ignores_old_program_images():
    cfg = AliyunConfig(
        access_key_id="test",
        access_key_secret="test",
        image_id="m-bhyg-old-account",
        biliticket_image_id="m-biliticket-old-account",
        cppticket_image_id="m-cppticket-old-account",
    )
    client = AliyunEcsClient(cfg)
    requests = []
    client.request = lambda action, params: requests.append((action, params)) or {
        "Images": {
            "Image": [
                {
                    "ImageId": "ubuntu_24_04_x64_new-account",
                    "ImageName": "ubuntu_24_04_x64",
                    "Description": "Ubuntu 24.04 64 bit",
                    "OSNameEn": "Ubuntu 24.04 64 bit",
                    "CreationTime": "2026-08-20T00:00:00Z",
                }
            ]
        }
    }

    assert client.resolve_public_image_id() == "ubuntu_24_04_x64_new-account"
    assert requests[0][0] == "DescribeImages"
    assert requests[0][1]["ImageOwnerAlias"] == "system"


def test_cloud_spot_params_are_added_only_for_spot_instances():
    regular = AliyunConfig(access_key_id="test", access_key_secret="test")
    spot = AliyunConfig(
        access_key_id="test",
        access_key_secret="test",
        spot_strategy="SpotAsPriceGo",
        spot_duration=1,
    )

    assert regular.spot_params() == {"SpotStrategy": "NoSpot"}
    assert spot.spot_params() == {
        "SpotStrategy": "SpotAsPriceGo",
        "SpotDuration": 1,
    }


def test_image_builder_package_url_keeps_token_and_selects_program():
    url = builder_package_url(
        "https://example.test/public/cloud/bootstrap/private-token.sh",
        "biliticket",
    )

    assert url == (
        "https://example.test/public/cloud/package/private-token.tar.xz"
        "?program=biliticket"
    )


def test_biliticket_custom_image_requires_bootstrap_url_for_latest_worker_source():
    cfg = AliyunConfig(
        access_key_id="test",
        access_key_secret="test",
        biliticket_image_id="m-biliticket",
        redis_host="127.0.0.1",
    )

    with pytest.raises(RuntimeError, match="CLOUD_BOOTSTRAP_URL"):
        cfg.validate_for_create("biliticket")

    with pytest.raises(RuntimeError, match="CLOUD_REPO_URL"):
        cfg.validate_for_create("bhyg")


def test_local_bootstrap_downloads_selected_prebuilt_package_without_unconditional_apt():
    script = local_bootstrap_script("token", "https://example.test", "biliticket")

    assert "package/token.tar.xz?program=biliticket" in script
    assert "report/token?program=biliticket" in script
    assert "package_download_started" in script
    assert "package_unpacked" in script
    assert "urllib.request.urlopen" in script
    assert 'tarfile.open(sys.argv[1], "r:*")' in script
    assert "apt-get" not in script
    assert "python3-venv" not in script
    assert "python3-pip" not in script
    assert "test -d /opt/ticket-system/worker-deps" in script


def test_biliticket_bootstrap_supports_sixteen_parallel_parts_without_affecting_bhyg():
    biliticket = local_bootstrap_script(
        "token",
        "https://example.test",
        "biliticket",
        parallel_parts=16,
    )
    bhyg = local_bootstrap_script(
        "token",
        "https://example.test",
        "bhyg",
        parallel_parts=16,
    )

    assert "ThreadPoolExecutor(max_workers=part_count)" in biliticket
    assert '"Range": "bytes=0-0"' in biliticket
    assert "'/tmp/ticket-system.tar.xz' 16" in biliticket
    assert "ThreadPoolExecutor" not in bhyg


def test_bhyg_local_bootstrap_restores_thin_source_package_flow():
    script = local_bootstrap_script("token", "https://example.test", "bhyg")

    assert "package/token.tar.gz?program=bhyg" in script
    assert "apt-get update" in script
    assert "python3-venv" in script
    assert "python3-pip" in script
    assert "test -d /opt/ticket-system/worker-deps" not in script


def test_cloud_archives_keep_tools_isolated(tmp_path, monkeypatch):
    root = tmp_path / "ticket-system"
    dispatcher = root / "ticket-dispatcher"
    (dispatcher / "src").mkdir(parents=True)
    (dispatcher / "main.py").write_text("pass\n", encoding="utf-8")
    (dispatcher / "requirements.txt").write_text("", encoding="utf-8")
    (dispatcher / "src" / "__init__.py").write_text("", encoding="utf-8")
    (root / "BHYG-main").mkdir()
    (root / "BHYG-main" / "main.py").write_text("pass\n", encoding="utf-8")
    bili = root / "biliticket1.3.1" / "analysis" / "reverse-current" / "linux-cloud"
    bili.mkdir(parents=True)
    (bili / "bili.bin").write_bytes(b"binary")
    original_bili = root / "biliticket1.3.1" / "analysis" / "reverse-current" / "linux"
    original_bili.mkdir(parents=True)
    (original_bili / "bili.bin").write_bytes(b"binary")
    (original_bili / "bili-no-anti-hook.bin").write_bytes(b"duplicate")
    deps = tmp_path / "deps"
    deps.mkdir()
    (deps / "marker.py").write_text("ok = True\n", encoding="utf-8")

    monkeypatch.setattr(cloud_mod, "ROOT", str(dispatcher))
    monkeypatch.setattr(
        cloud_mod,
        "_add_worker_dependencies",
        lambda tar, program: tar.add(deps / "marker.py", arcname="worker-deps/marker.py"),
    )

    archives = {}
    try:
        for program in ("bhyg", "biliticket"):
            archives[program] = cloud_mod.build_local_source_archive(program)
            with tarfile.open(archives[program]) as archive:
                names = archive.getnames()
            assert ("worker-deps/marker.py" in names) is (program == "biliticket")
            assert any(name.startswith("BHYG-main") for name in names) is (program == "bhyg")
            assert any(name.startswith("biliticket1.3.1") for name in names) is (program == "biliticket")
            assert not any("bili-no-anti-hook.bin" in name for name in names)
    finally:
        for archive in archives.values():
            if os.path.exists(archive):
                os.unlink(archive)


def test_worker_source_overlay_contains_dispatcher_without_blackbox(tmp_path, monkeypatch):
    root = tmp_path / "ticket-system"
    dispatcher = root / "ticket-dispatcher"
    (dispatcher / "src").mkdir(parents=True)
    (dispatcher / "main.py").write_text("pass\n", encoding="utf-8")
    (dispatcher / "requirements.txt").write_text("", encoding="utf-8")
    (dispatcher / "src" / "worker_agent.py").write_text(
        "OUTPUT_COMPLETE = True\n",
        encoding="utf-8",
    )
    (root / "biliticket1.3.1").mkdir()
    (root / "biliticket1.3.1" / "bili.bin").write_bytes(b"blackbox")
    monkeypatch.setattr(cloud_mod, "ROOT", str(dispatcher))

    archive = cloud_mod.build_local_worker_source_archive()
    try:
        with tarfile.open(archive) as packaged:
            names = packaged.getnames()
        assert "ticket-dispatcher/src/worker_agent.py" in names
        assert not any(name.startswith("biliticket1.3.1") for name in names)
        assert not any(name.startswith("worker-deps") for name in names)
    finally:
        os.unlink(archive)


def test_order_check_refills_only_due_jobs_and_keeps_retry_interval(tmp_path, monkeypatch):
    from concurrent.futures import Future
    from src.bus import InMemoryBus
    from src.clock import FakeClock

    clock = FakeClock(100)
    monkeypatch.setattr("src.collector.time", SimpleNamespace(time=clock.now))
    monkeypatch.setenv("BILITICKET_ORDER_WORKERS", "1")
    store = Store(str(tmp_path / "scheduler.db"))
    collector = Collector(bus=InMemoryBus(), store=store, notifier=SimpleNamespace())
    assert collector._order_max_in_flight == 2
    submitted = []

    def submit(_verify, attempt, _include_cancelled):
        submitted.append(attempt["task_id"])
        return Future()

    monkeypatch.setattr(collector._biliticket_order_pool, "submit", submit)
    for job_id in ("new", "older", "oldest"):
        job = _job().model_copy(update={"job_id": job_id, "task_id": job_id})
        store.record_attempt(job)
        store.record_result(AttemptResult(job_id=job_id, worker_id=job.worker_id, success=True, ts=99))
        collector._biliticket_order_pending[job_id] = 1000
    collector._biliticket_order_next_check.update(new=100, older=99, oldest=98)
    collector._schedule_biliticket_order_checks()
    assert submitted == ["oldest", "older"]
    collector._biliticket_order_futures["older"].set_result(None)
    clock.advance(0.2)
    collector._poll_biliticket_order_checks()
    collector._schedule_biliticket_order_checks()
    assert submitted == ["oldest", "older", "new"]
    clock.advance(0.05)
    collector._biliticket_order_futures["new"].set_result(None)
    collector._poll_biliticket_order_checks()
    with monkeypatch.context() as patch:
        patch.setattr(store, "get_result", lambda *_: pytest.fail("未到重试时间不应读库"))
        clock.advance(2.9)
        collector._schedule_biliticket_order_checks()
    clock.advance(0.2)
    collector._schedule_biliticket_order_checks()
    assert submitted == ["oldest", "older", "new", "older"]
    store.close()


@pytest.mark.parametrize("value", ["0", "13", "invalid"])
def test_invalid_order_worker_setting_keeps_default(monkeypatch, value):
    from src.collector import _order_workers

    monkeypatch.setenv("BILITICKET_ORDER_WORKERS", value)
    assert _order_workers() == 6


def test_confirmed_matches_share_output_and_heartbeat_reads(tmp_path, monkeypatch):
    from src.bus import InMemoryBus

    store = Store(str(tmp_path / "scheduler.db"))
    bus = InMemoryBus()
    collector = Collector(bus=bus, store=store, notifier=SimpleNamespace())
    for name in ("first", "second"):
        job = _job().model_copy(update={"job_id": name, "worker_id": name})
        store.record_attempt(job)
        store.mark_attempt_output_complete(name)
        bus.heartbeat(name, {"status": "busy", "current_job_id": name})
        collector._process_biliticket_order_match(
            name, store.get_attempt(name), {"order_id": "order-" + name}, defer=True,
        )

    reads = []
    queries = []
    get_workers = bus.get_workers
    output_states = store.order_output_states
    monkeypatch.setattr(bus, "get_workers", lambda ids: reads.append(list(ids)) or get_workers(ids))
    monkeypatch.setattr(store, "order_output_states", lambda ids: queries.append(list(ids)) or output_states(ids))
    monkeypatch.setattr(bus, "list_workers", lambda: pytest.fail("不应全量查询心跳"))
    collector._flush_biliticket_order_confirmed()
    assert reads == queries == [["first", "second"]]
    assert set(collector._biliticket_order_confirmed) == {"first", "second"}

    # 完成前不释放，写入失败时保留严格匹配证据供下轮处理。
    bus.heartbeat("first", {"status": "idle"})
    attempted = []
    monkeypatch.setattr(collector, "_save_result", lambda result, **kw: attempted.append(result.job_id) or False)
    collector._flush_biliticket_order_confirmed()
    assert attempted == ["first"]
    assert "first" in collector._biliticket_order_confirmed
    collector._shutdown()
