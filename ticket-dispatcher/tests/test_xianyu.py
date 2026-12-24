"""闲鱼扫码登录、加密会话与收益查询权限测试。"""

import asyncio
import base64
import sqlite3
from types import SimpleNamespace
from urllib.parse import parse_qs

from fastapi import HTTPException
import httpx
import pytest

from src.platform import xianyu


def _request(role="super_admin", user_id=1, agent_level=None):
    user = {"id": user_id, "username": "tester", "role": role}
    if agent_level is not None:
        user["agent_level"] = agent_level
    return SimpleNamespace(
        state=SimpleNamespace(admin_user=user)
    )


def test_xianyu_repository_encrypts_session_cookies_and_caches_prices(tmp_path):
    repository = xianyu.XianyuRepository(
        str(tmp_path / "xianyu.db"),
        secret=b"x" * 32,
    )
    cookies = [{
        "name": "cookie2",
        "value": "plain-session-secret",
        "domain": ".goofish.com",
        "path": "/",
        "expires": None,
        "secure": True,
    }]

    status = repository.save_session("测试闲鱼", "10001", cookies)
    assert status["connected"] is True
    assert status["account_name"] == "测试闲鱼"
    assert repository.load_cookies() == cookies

    with sqlite3.connect(tmp_path / "xianyu.db") as db:
        ciphertext = db.execute(
            "SELECT cookies_ciphertext FROM xianyu_admin_sessions "
            "WHERE owner_admin_id=0"
        ).fetchone()[0]
    assert "plain-session-secret" not in ciphertext
    assert "cookie2" not in ciphertext

    saved = repository.save_price({
        "order_id": "3316528560039024990",
        "amount_cents": 68800,
        "item_title": "票务服务",
        "status_text": "交易成功",
        "queried_at": 100,
    })
    assert saved["amount_yuan"] == "688.00"
    assert repository.cached_prices(["3316528560039024990"])[
        "3316528560039024990"
    ]["amount_cents"] == 68800


def test_actual_revenue_report_is_encrypted_and_overrides_platform_amount(tmp_path):
    database = tmp_path / "xianyu.db"
    repository = xianyu.XianyuRepository(str(database), secret=b"x" * 32)
    order_id = "3316528560039024990"
    evidence = b"\x89PNG\r\n\x1a\nprivate-proof"
    repository.save_price({
        "order_id": order_id,
        "amount_cents": 68800,
        "item_title": "票务服务",
        "status_text": "已发货",
        "queried_at": 100,
    })

    report = repository.save_actual_report(
        order_id=order_id,
        order_owner_admin_id=7,
        amount_cents=65000,
        evidence_mime="image/png",
        evidence_name="凭证.png",
        evidence_content=evidence,
        note="扣除退款差额",
        reporter_admin_id=7,
        reporter_name="管理员甲",
    )
    effective = xianyu._effective_prices(
        repository,
        repository.cached_prices([order_id]),
        [order_id],
    )[order_id]

    assert effective["amount_cents"] == 65000
    assert effective["xianyu_amount_cents"] == 68800
    assert effective["amount_source"] == "manual"
    assert effective["actual_report"]["reporter_name"] == "管理员甲"
    assert repository.actual_report_evidence(report["id"])["content"] == evidence
    with sqlite3.connect(database) as db:
        ciphertext = db.execute(
            "SELECT evidence_ciphertext FROM xianyu_actual_revenue_reports"
        ).fetchone()[0]
    assert "private-proof" not in ciphertext


def test_actual_revenue_amount_allows_zero_but_rejects_negative_values():
    assert xianyu._actual_amount_cents("0") == 0
    assert xianyu._actual_amount_cents("0.00") == 0
    with pytest.raises(HTTPException) as negative:
        xianyu._actual_amount_cents("-0.01")
    assert negative.value.status_code == 400


def test_removing_actual_revenue_restores_platform_amount_without_revealing_older_report(tmp_path):
    repository = xianyu.XianyuRepository(
        str(tmp_path / "xianyu.db"),
        secret=b"x" * 32,
    )
    order_id = "3316528560039024990"
    repository.save_price({
        "order_id": order_id,
        "amount_cents": 68800,
        "item_title": "票务服务",
        "status_text": "交易成功",
        "queried_at": 100,
    })
    for amount_cents in (65000, 62000):
        repository.save_actual_report(
            order_id=order_id,
            order_owner_admin_id=7,
            amount_cents=amount_cents,
            evidence_mime="image/png",
            evidence_name="凭证.png",
            evidence_content=b"\x89PNG\r\n\x1a\nproof",
            note="人工调整",
            reporter_admin_id=7,
            reporter_name="一级代理甲",
        )

    removed = repository.remove_actual_reports(
        order_id=order_id,
        order_owner_admin_id=7,
        removed_by_admin_id=7,
        removed_by_name="一级代理甲",
    )
    effective = xianyu._effective_prices(
        repository,
        repository.cached_prices([order_id]),
        [order_id],
    )[order_id]

    assert removed["removed_reports"] == 2
    assert effective["amount_cents"] == 68800
    assert effective["amount_source"] == "xianyu"
    assert "actual_report" not in effective

    newest = repository.save_actual_report(
        order_id=order_id,
        order_owner_admin_id=7,
        amount_cents=61000,
        evidence_mime="image/png",
        evidence_name="新凭证.png",
        evidence_content=b"\x89PNG\r\n\x1a\nnew-proof",
        note="重新上报",
        reporter_admin_id=7,
        reporter_name="一级代理甲",
    )
    assert repository.latest_actual_reports([order_id])[order_id]["id"] == newest["id"]


def test_actual_revenue_report_allows_optional_image_and_keeps_order_scope(tmp_path, monkeypatch):
    repository = xianyu.XianyuRepository(
        str(tmp_path / "xianyu.db"),
        secret=b"x" * 32,
    )
    order_id = "3316528560039024990"
    monkeypatch.setattr(xianyu, "_repository", lambda: repository)
    monkeypatch.setattr(
        xianyu,
        "_visible_success_xianyu_owners",
        lambda _user: {order_id: 7},
    )
    monkeypatch.setattr(xianyu, "_record_admin_operation", lambda *_a, **_k: None)

    without_image = xianyu.xianyu_actual_revenue_report(
        order_id,
        {"amount_yuan": "650.00"},
        _request(role="admin", user_id=7),
    )
    assert without_image["order"]["amount_cents"] == 65000
    assert without_image["report"]["evidence_available"] is False
    assert repository.actual_report_evidence(without_image["report"]["id"]) is None
    with pytest.raises(HTTPException) as no_evidence:
        xianyu.xianyu_actual_revenue_evidence_content(
            without_image["report"]["id"], _request(role="admin", user_id=7),
        )
    assert no_evidence.value.status_code == 404

    png = base64.b64encode(b"\x89PNG\r\n\x1a\nproof").decode("ascii")
    saved = xianyu.xianyu_actual_revenue_report(
        order_id,
        {
            "amount_yuan": "650.00",
            "evidence_data_url": f"data:image/png;base64,{png}",
            "evidence_name": "凭证.png",
        },
        _request(role="admin", user_id=7),
    )
    assert saved["order"]["amount_cents"] == 65000
    assert saved["report"]["evidence_available"] is True
    evidence = xianyu.xianyu_actual_revenue_evidence(
        saved["report"]["id"],
        _request(role="admin", user_id=7),
    )
    assert base64.b64decode(evidence["data_base64"]) == b"\x89PNG\r\n\x1a\nproof"
    evidence_content = xianyu.xianyu_actual_revenue_evidence_content(
        saved["report"]["id"],
        _request(role="admin", user_id=7),
    )
    assert evidence_content.body == b"\x89PNG\r\n\x1a\nproof"
    assert evidence_content.media_type == "image/png"
    assert evidence_content.headers["cache-control"] == "private, max-age=86400, immutable"
    assert evidence_content.headers["vary"] == "Authorization, X-Admin-Perspective"
    assert evidence_content.headers["x-content-type-options"] == "nosniff"

    reused = xianyu.xianyu_actual_revenue_report(
        order_id,
        {"amount_yuan": "620.00", "evidence_report_id": saved["report"]["id"]},
        _request(role="admin", user_id=7),
    )
    assert reused["report"]["evidence_available"] is True
    cleared = xianyu.xianyu_actual_revenue_report(
        order_id, {"amount_yuan": "0.00"}, _request(role="admin", user_id=7),
    )
    assert cleared["order"]["amount_cents"] == 0
    assert cleared["report"]["evidence_available"] is False

    removed = xianyu.xianyu_actual_revenue_remove(
        order_id,
        _request(role="admin", user_id=7),
    )
    assert removed["status"] == "removed"
    assert removed["order"]["amount_source"] == "xianyu"
    assert "actual_report" not in removed["order"]
    with pytest.raises(HTTPException) as already_removed:
        xianyu.xianyu_actual_revenue_remove(
            order_id,
            _request(role="admin", user_id=7),
        )
    assert already_removed.value.status_code == 404

    monkeypatch.setattr(xianyu, "_visible_success_xianyu_owners", lambda _user: {})
    with pytest.raises(HTTPException) as hidden:
        xianyu.xianyu_actual_revenue_evidence(
            saved["report"]["id"],
            _request(role="admin", user_id=8),
        )
    assert hidden.value.status_code == 404
    with pytest.raises(HTTPException) as hidden_content:
        xianyu.xianyu_actual_revenue_evidence_content(
            saved["report"]["id"],
            _request(role="admin", user_id=8),
        )
    assert hidden_content.value.status_code == 404


@pytest.mark.parametrize("evidence", [
    {"evidence_data_url": "invalid-image"},
    {"evidence_report_id": 999},
])
def test_optional_evidence_still_rejects_invalid_supplied_images(tmp_path, monkeypatch, evidence):
    repository = xianyu.XianyuRepository(str(tmp_path / "xianyu.db"), secret=b"x" * 32)
    order_id = "3316528560039024990"
    monkeypatch.setattr(xianyu, "_repository", lambda: repository)
    monkeypatch.setattr(xianyu, "_visible_success_xianyu_owners", lambda _user: {order_id: 7})
    with pytest.raises(HTTPException) as invalid:
        xianyu.xianyu_actual_revenue_report(
            order_id, {"amount_yuan": "650.00", **evidence}, _request(role="admin", user_id=7),
        )
    assert invalid.value.status_code == 400
    assert repository.latest_actual_reports([order_id]) == {}


def test_xianyu_sessions_are_isolated_by_admin(tmp_path):
    repository = xianyu.XianyuRepository(
        str(tmp_path / "xianyu.db"),
        secret=b"x" * 32,
    )
    first = [{"name": "cookie2", "value": "first"}]
    second = [{"name": "cookie2", "value": "second"}]

    repository.save_session("账号甲", "10001", first, 7)
    repository.save_session("账号乙", "10002", second, 8)

    assert repository.status(7)["account_name"] == "账号甲"
    assert repository.status(8)["account_name"] == "账号乙"
    assert repository.load_cookies(7) == first
    assert repository.load_cookies(8) == second
    repository.clear_session(7)
    assert repository.status(7)["connected"] is False
    assert repository.status(8)["connected"] is True


def test_repository_migrates_and_resets_session_expiry_confirmation(tmp_path):
    database = tmp_path / "xianyu.db"
    with sqlite3.connect(database) as db:
        db.execute(
            """
            CREATE TABLE xianyu_admin_sessions (
                owner_admin_id INTEGER PRIMARY KEY,
                account_name TEXT NOT NULL,
                account_id TEXT NOT NULL DEFAULT '',
                cookies_ciphertext TEXT NOT NULL,
                updated_at INTEGER NOT NULL,
                verified_at INTEGER NOT NULL
            )
            """
        )

    repository = xianyu.XianyuRepository(str(database), secret=b"x" * 32)
    repository.save_session(
        "账号甲",
        "10001",
        [{"name": "cookie2", "value": "first"}],
        7,
    )
    first = repository.confirm_session_expired(7, now=1000)
    assert first == {"count": 1, "counted": True, "cleared": False}

    repository.save_session(
        "账号甲",
        "10001",
        [{"name": "cookie2", "value": "refreshed"}],
        7,
    )
    after_success = repository.confirm_session_expired(
        7,
        now=1000 + xianyu._SESSION_EXPIRY_CONFIRM_INTERVAL_SECONDS,
    )

    assert after_success == {"count": 1, "counted": True, "cleared": False}
    assert repository.status(7)["connected"] is True
    with sqlite3.connect(database) as db:
        columns = {
            row[1] for row in db.execute("PRAGMA table_info(xianyu_admin_sessions)")
        }
    assert {"expiry_failure_count", "expiry_failure_last_at"} <= columns


def test_legacy_global_session_is_claimed_by_super_admin(tmp_path):
    database = tmp_path / "xianyu.db"
    repository = xianyu.XianyuRepository(str(database), secret=b"x" * 32)
    cookies = [{"name": "cookie2", "value": "legacy"}]
    with sqlite3.connect(database) as db:
        db.execute(
            """
            INSERT INTO xianyu_session
                (id, account_name, account_id, cookies_ciphertext, updated_at, verified_at)
            VALUES (1, ?, ?, ?, 100, 100)
            """,
            ("原超级管理员闲鱼", "10001", repository._encrypt_cookies(cookies)),
        )

    repository.claim_legacy_session(1)

    assert repository.status(1)["account_name"] == "原超级管理员闲鱼"
    assert repository.load_cookies(1) == cookies
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM xianyu_session").fetchone()[0] == 0


def test_order_price_parser_reads_web_detail_amount_in_yuan():
    payload = {
        "priceInfo": {"amount": {"value": "688.50"}},
        "itemInfo": {"title": "测试商品"},
        "commonInfo": {"statusText": "交易成功"},
    }

    assert xianyu._yuan_to_cents(xianyu._price_value(payload)) == 68850


def test_order_price_parser_reads_componentized_web_detail_amount():
    payload = {
        "commonInfo": {"createTime": "2026-08-09 12:00:00"},
        "components": [
            {
                "render": "orderStatusVO",
                "data": {"orderStatusInfo": {"title": "交易成功"}},
            },
            {
                "render": "orderInfoVO",
                "data": {
                    "itemInfo": {"title": "测试商品", "price": "200.00"},
                    "priceInfo": {"amount": {"value": "200.00"}},
                },
            },
        ],
    }

    assert xianyu._yuan_to_cents(xianyu._price_value(payload)) == 20000


def test_order_status_parser_reads_shipped_detail_title_and_nodes():
    payload = {
        "components": [{
            "render": "orderStatusVO",
            "data": {
                "orderStatusInfo": {"title": "已发货, 待买家确认收货"},
                "orderStatusNodeList": [
                    {"completed": True, "title": "已付款"},
                    {"completed": True, "title": "已发货"},
                    {"completed": False, "title": "待收货"},
                ],
            },
        }],
    }

    assert xianyu._order_status_text(payload) == "已发货"


def test_order_status_parser_distinguishes_pending_completed_and_refunded():
    pending = {
        "components": [{
            "render": "orderStatusVO",
            "data": {
                "orderStatusNodeList": [
                    {"completed": True, "title": "已付款"},
                    {"completed": False, "title": "待发货"},
                ],
            },
        }],
    }
    completed = {
        "components": [{
            "render": "orderStatusVO",
            "data": {"orderStatusInfo": {"title": "交易成功"}},
        }],
    }
    refunded = {
        "components": [{
            "render": "orderStatusVO",
            "data": {"orderStatusInfo": {"title": "交易关闭，有退款"}},
        }],
    }

    assert xianyu._order_status_text(pending) == "待发货"
    assert xianyu._order_status_text(completed) == "交易完成"
    assert xianyu._order_status_text(refunded) == "已退款"


def test_visible_xianyu_orders_require_success_and_owner_scope(monkeypatch):
    requested_owners = []

    class Store:
        def get_audit_attempts(self, owner_admin_id=None):
            requested_owners.append(("attempts", owner_admin_id))
            return [
                {
                    "job_id": "job-ok",
                    "worker_id": "worker-ok",
                    "result_success": True,
                    "order_id": "8001000000000001",
                },
                {
                    "job_id": "job-failed",
                    "worker_id": "worker-failed",
                    "result_success": False,
                    "order_id": "",
                },
            ]

        def get_audit_applications(self, owner_admin_id=None):
            requested_owners.append(("applications", owner_admin_id))
            return [
                {
                    "job_id": "job-ok",
                    "application_worker_id": "worker-ok",
                    "xianyu_order_id": "3316528560039024990",
                },
                {
                    "job_id": "job-failed",
                    "application_worker_id": "worker-failed",
                    "xianyu_order_id": "3316528560039024991",
                },
            ]

    store = Store()
    owners = xianyu._visible_success_xianyu_owners(
        {"id": 7, "role": "admin"},
        attempts=store.get_audit_attempts(owner_admin_id=7),
        applications=store.get_audit_applications(owner_admin_id=7),
    )
    assert set(owners) == {"3316528560039024990"}
    assert owners == {
        "3316528560039024990": 7,
    }
    assert requested_owners == [("attempts", 7), ("applications", 7)]


def test_first_screen_snapshots_use_local_cached_data_only(monkeypatch):
    order_id = "3316528560039024990"

    class Repository:
        def status(self, owner_admin_id):
            return {"connected": True, "owner_admin_id": owner_admin_id}

        def statuses(self, owner_ids):
            return [{"owner_admin_id": value} for value in sorted(owner_ids or {1, 2})]

        def cached_prices(self, order_ids):
            return {
                value: {
                    "order_id": value,
                    "amount_cents": 1200,
                    "status_text": "交易成功",
                    "cached": True,
                }
                for value in order_ids
            }

        def latest_actual_reports(self, _order_ids):
            return {}

    repository = Repository()
    monkeypatch.setattr(xianyu, "_repository_for", lambda _user: repository)
    monkeypatch.setattr(
        xianyu,
        "_visible_success_xianyu_owners",
        lambda _user: {order_id: 7},
    )

    request = _request(role="admin", user_id=7)
    management = xianyu.xianyu_management_snapshot(request)
    revenue = xianyu.xianyu_cached_revenue_snapshot(request)

    assert management["session"]["owner_admin_id"] == 7
    assert management["sessions"] == [{"owner_admin_id": 7}]
    assert revenue["session"]["connected"] is True
    assert revenue["orders"] == [{
        "order_id": order_id,
        "owner_admin_id": 7,
        "amount_cents": 1200,
        "status_text": "交易成功",
        "cached": True,
        "amount_source": "xianyu",
        "xianyu_amount_cents": 1200,
    }]


def test_price_endpoint_rejects_order_outside_current_admin_scope(monkeypatch):
    monkeypatch.setattr(
        xianyu,
        "_visible_success_xianyu_owners",
        lambda _user: {"3316528560039024990": 7},
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(xianyu.xianyu_order_prices(
            {"order_ids": ["3316528560039024999"]},
            _request(role="admin", user_id=7),
        ))
    assert exc.value.status_code == 404


def test_price_endpoint_keeps_missing_login_explicit(monkeypatch):
    class Repository:
        def cached_prices(self, _order_ids):
            return {}

        def load_cookies(self, _owner_admin_id):
            return None

        def status(self, _owner_admin_id):
            return {"connected": False, "account_name": ""}

    monkeypatch.setattr(
        xianyu,
        "_visible_success_xianyu_owners",
        lambda _user: {"3316528560039024990": 7},
    )
    monkeypatch.setattr(xianyu, "_repository", lambda: Repository())

    result = asyncio.run(xianyu.xianyu_order_prices(
        {"order_ids": ["3316528560039024990"]},
        _request(role="admin", user_id=7),
    ))
    assert result["session"]["connected"] is False
    assert "扫码登录" in result["orders"][0]["error"]
    assert "amount_cents" not in result["orders"][0]


def test_price_endpoint_keeps_recovery_credentials_after_spaced_expiry_confirmations(
    tmp_path,
    monkeypatch,
):
    order_id = "3316528560039024990"
    repository = xianyu.XianyuRepository(
        str(tmp_path / "xianyu.db"),
        secret=b"x" * 32,
    )
    repository.save_session(
        "测试闲鱼",
        "10001",
        [{"name": "cookie2", "value": "session"}],
        7,
    )
    clock = {"now": 1000}

    class Client:
        def __init__(self):
            self.cookies = httpx.Cookies()

        async def aclose(self):
            return None

    async def expired(_client):
        raise xianyu.XianyuSessionExpired("上游暂时返回 SESSION_EXPIRED")

    monkeypatch.setattr(xianyu.time, "time", lambda: clock["now"])
    monkeypatch.setattr(
        xianyu,
        "_visible_success_xianyu_owners",
        lambda _user: {order_id: 7},
    )
    monkeypatch.setattr(xianyu, "_repository", lambda: repository)
    monkeypatch.setattr(
        xianyu,
        "_client_from_cookie_records",
        lambda _records: Client(),
    )
    monkeypatch.setattr(xianyu, "_verify_account", expired)

    first = asyncio.run(xianyu.xianyu_order_prices(
        {"order_ids": [order_id], "force": True},
        _request(role="admin", user_id=7),
    ))

    assert first["session"]["connected"] is False
    assert first["session"]["verification_state"] == "expired"
    assert "保留登录状态" in first["orders"][0]["error"]
    assert repository.load_cookies(7) is not None

    same_burst = asyncio.run(xianyu.xianyu_order_prices(
        {"order_ids": [order_id], "force": True},
        _request(role="admin", user_id=7),
    ))

    assert same_burst["session"]["connected"] is False
    assert "保留登录状态" in same_burst["orders"][0]["error"]

    clock["now"] += xianyu._SESSION_EXPIRY_CONFIRM_INTERVAL_SECONDS
    second = asyncio.run(xianyu.xianyu_order_prices(
        {"order_ids": [order_id], "force": True},
        _request(role="admin", user_id=7),
    ))

    assert second["session"]["connected"] is False
    assert "重新扫码登录" in second["orders"][0]["error"]
    assert repository.load_cookies(7) is not None
    assert repository.status(7)["verification_state"] == "expired"


def test_non_forced_price_refresh_never_counts_or_clears_expired_session(
    tmp_path,
    monkeypatch,
):
    order_id = "3316528560039024990"
    repository = xianyu.XianyuRepository(
        str(tmp_path / "xianyu.db"),
        secret=b"x" * 32,
    )
    repository.save_session(
        "测试闲鱼",
        "10001",
        [{"name": "cookie2", "value": "session"}],
        7,
    )
    clock = {"now": 1000}

    class Client:
        def __init__(self):
            self.cookies = httpx.Cookies()

        async def aclose(self):
            return None

    async def expired(_client):
        raise xianyu.XianyuSessionExpired("上游暂时返回 SESSION_EXPIRED")

    monkeypatch.setattr(xianyu.time, "time", lambda: clock["now"])
    monkeypatch.setattr(
        xianyu,
        "_visible_success_xianyu_owners",
        lambda _user: {order_id: 7},
    )
    monkeypatch.setattr(xianyu, "_repository", lambda: repository)
    monkeypatch.setattr(
        xianyu,
        "_client_from_cookie_records",
        lambda _records: Client(),
    )
    monkeypatch.setattr(xianyu, "_verify_account", expired)

    for _ in range(3):
        result = asyncio.run(xianyu.xianyu_order_prices(
            {"order_ids": [order_id]},
            _request(role="admin", user_id=7),
        ))
        assert result["session"]["connected"] is False
        assert result["session"]["has_session"] is True
        assert "保留登录状态" in result["orders"][0]["error"]
        clock["now"] += xianyu._SESSION_EXPIRY_CONFIRM_INTERVAL_SECONDS

    with repository._connect() as db:
        row = db.execute(
            "SELECT expiry_failure_count FROM xianyu_admin_sessions "
            "WHERE owner_admin_id=7"
        ).fetchone()
    assert row["expiry_failure_count"] == 0
    assert repository.load_cookies(7) is not None


def test_non_forced_price_refresh_preserves_session_when_cookie_load_reports_expired(
    monkeypatch,
):
    order_id = "3316528560039024990"

    class Repository:
        def cached_prices(self, _order_ids):
            return {}

        def load_cookies(self, _owner_admin_id):
            raise xianyu.XianyuSessionExpired("Cookie 解密暂时异常")

        def confirm_session_expired(self, _owner_admin_id):
            raise AssertionError("非强制查询不应累计失效确认")

        def status(self, owner_admin_id):
            return {"owner_admin_id": owner_admin_id, "connected": True}

    monkeypatch.setattr(
        xianyu,
        "_visible_success_xianyu_owners",
        lambda _user: {order_id: 7},
    )
    monkeypatch.setattr(xianyu, "_repository", lambda: Repository())

    result = asyncio.run(xianyu.xianyu_order_prices(
        {"order_ids": [order_id]},
        _request(),
    ))

    assert result["session"]["connected"] is True
    assert "保留登录状态" in result["orders"][0]["error"]


def test_price_endpoint_can_return_cache_without_waiting_for_xianyu(monkeypatch):
    class Repository:
        def cached_prices(self, _order_ids):
            return {
                "3316528560039024990": {
                    "order_id": "3316528560039024990",
                    "amount_cents": 68800,
                    "queried_at": 100,
                }
            }

        def load_cookies(self, _owner_admin_id):
            raise AssertionError("cached_only 不应读取或请求闲鱼登录态")

        def status(self, _owner_admin_id):
            return {"connected": True, "account_name": "测试闲鱼"}

    monkeypatch.setattr(
        xianyu,
        "_visible_success_xianyu_owners",
        lambda _user: {"3316528560039024990": 7},
    )
    monkeypatch.setattr(xianyu, "_repository", lambda: Repository())

    result = asyncio.run(xianyu.xianyu_order_prices(
        {"order_ids": ["3316528560039024990"], "cached_only": True},
        _request(role="admin", user_id=7),
    ))

    assert result["orders"][0]["amount_cents"] == 68800


def test_order_price_endpoint_limits_upstream_concurrency_to_two(monkeypatch):
    order_ids = [f"33165285600390249{index:02d}" for index in range(5)]
    active = 0
    peak = 0

    class Client:
        def __init__(self):
            self.cookies = httpx.Cookies()

        async def aclose(self):
            return None

    class Repository:
        def cached_prices(self, _order_ids):
            return {}

        def load_cookies(self, _owner_admin_id):
            return [{"name": "cookie2", "value": "session"}]

        def save_price(self, value):
            return {**value, "cached": False}

        def save_session(self, *_args, **_kwargs):
            return self.status(1)

        def status(self, _owner_admin_id):
            return {"connected": True, "account_name": "测试闲鱼"}

    async def verify(_client):
        return {"account_name": "测试闲鱼", "account_id": "10001"}

    async def fetch(_client, order_id):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return {
            "order_id": order_id,
            "amount_cents": 100,
            "item_title": "测试商品",
            "status_text": "交易成功",
            "queried_at": 100,
        }

    monkeypatch.setattr(xianyu, "_visible_success_xianyu_owners", lambda _user: {
        order_id: 1 for order_id in order_ids
    })
    monkeypatch.setattr(xianyu, "_repository", lambda: Repository())
    monkeypatch.setattr(xianyu, "_client_from_cookie_records", lambda _records: Client())
    monkeypatch.setattr(xianyu, "_verify_account", verify)
    monkeypatch.setattr(xianyu, "_fetch_order_price", fetch)

    result = asyncio.run(xianyu.xianyu_order_prices(
        {"order_ids": order_ids},
        _request(),
    ))

    assert peak == 2
    assert len(result["orders"]) == 5


def test_merchant_order_parser_keeps_only_reconciliation_fields():
    parsed = xianyu._parse_merchant_order({
        "commonData": {
            "orderId": "3316528560039024990",
            "itemId": "9876543210",
            "orderStatus": "待发货",
            "createTime": "2026-08-15 12:30:45",
            "inRefund": "false",
        },
        "itemInfo": {"skuInfo": "票类:普"},
        "buyerInfoVO": {
            "userNick": "不应返回的买家昵称",
            "phone": "13800000000",
        },
    })

    assert parsed == {
        "order_id": "3316528560039024990",
        "item_id": "9876543210",
        "status": "pending_ship",
        "status_text": "待发货",
        "created_at": "2026-08-15 12:30:45",
        "spec_name": "票类",
        "spec_value": "普",
    }


def test_merchant_order_parser_supports_processing_status():
    parsed = xianyu._parse_merchant_order({
        "commonData": {
            "orderId": "3316528560039024990",
            "itemId": "9876543210",
            "orderStatus": "处理中",
        },
    })

    assert parsed["status"] == "processing"
    assert parsed["status_text"] == "处理中"


def test_order_spec_parser_reads_componentized_detail_and_chinese_separator():
    payload = {
        "components": [{
            "render": "orderInfoVO",
            "data": {"itemInfo": {"skuInfo": "票类：普通票"}},
        }],
    }

    assert xianyu._order_spec_parts(payload) == ("票类", "普通票")


def test_task_account_name_prefers_current_real_username_and_hides_internal_id():
    accounts = {
        "bili_94173063514": SimpleNamespace(username="当前真实账号名"),
    }

    assert xianyu._task_account_name({
        "account_id": "bili_94173063514",
        "username": "提交时账号名",
        "account_label": "bili_94173063514",
    }, accounts) == "当前真实账号名"
    assert xianyu._task_account_name({
        "account_id": "bili_deleted",
        "account_label": "bili_deleted",
    }, accounts) == "账号已删除"


def test_merchant_order_fetch_uses_pending_ship_query_and_paginates(monkeypatch):
    requested = []

    async def fetch(_client, data):
        requested.append(dict(data))
        page = data["pageNumber"]
        return {
            "data": {
                "module": {
                    "items": [{
                        "commonData": {
                            "orderId": f"331652856003902499{page}",
                            "itemId": "9876543210",
                            "orderStatus": "待发货",
                            "createTime": f"2026-08-15 12:3{page}:00",
                        },
                    }],
                    "nextPage": "true" if page == 1 else "false",
                    "totalCount": "2",
                },
            },
        }

    monkeypatch.setattr(xianyu, "_merchant_mtop_request", fetch)
    result = asyncio.run(xianyu._fetch_merchant_orders(object(), "pending_ship"))

    assert [item["pageNumber"] for item in requested] == [1, 2]
    assert all(item["queryCode"] == "NOT_SHIP" for item in requested)
    assert [item["order_id"] for item in result["orders"]] == [
        "3316528560039024991",
        "3316528560039024992",
    ]
    assert result["truncated"] is False


def test_merchant_order_request_uses_seller_post_contract():
    captured = {}

    async def handler(request):
        captured["method"] = request.method
        captured["query"] = dict(request.url.params)
        captured["form"] = parse_qs((await request.aread()).decode())
        captured["headers"] = dict(request.headers)
        return httpx.Response(200, json={"ret": ["SUCCESS::调用成功"], "data": {}})

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            cookies={"_m_h5_tk": "token_123"},
        ) as client:
            return await xianyu._merchant_mtop_request(client, {"pageNumber": 1})

    result = asyncio.run(run())

    assert result["ret"][0].startswith("SUCCESS")
    assert captured["method"] == "POST"
    assert captured["query"]["appKey"] == "34839810"
    assert captured["query"]["api"] == "mtop.taobao.idle.trade.merchant.sold.get"
    assert captured["form"]["data"] == ['{"pageNumber":1}']
    assert captured["headers"]["idle_site_biz_code"] == "COMMONPRO"


def test_missing_application_query_filters_activity_owner_item_and_current_tasks(tmp_path, monkeypatch):
    existing_order = "3316528560039024990"
    missing_order = "3316528560039024991"
    other_item_order = "3316528560039024992"
    unmatched_application_order = "3316528560039024999"
    loaded_owners = []

    class Client:
        def __init__(self, owner_admin_id):
            self.owner_admin_id = owner_admin_id
            self.cookies = httpx.Cookies()

        async def aclose(self):
            return None

    class Repository(xianyu.XianyuRepository):
        def statuses(self, owner_ids):
            assert owner_ids is None
            return [
                {"owner_admin_id": 7, "connected": True, "account_name": "代理七闲鱼"},
                {"owner_admin_id": 8, "connected": True, "account_name": "代理八闲鱼"},
            ]

        def load_cookies(self, owner_admin_id):
            loaded_owners.append(owner_admin_id)
            return [{"owner_admin_id": owner_admin_id}]

        def status(self, owner_admin_id):
            return {"owner_admin_id": owner_admin_id, "connected": True, "account_name": "代理七闲鱼"}

        def save_session(self, *_args, **_kwargs):
            return None

    async def fetch(client, status, **_kwargs):
        assert client.owner_admin_id == 7
        assert status == "pending_ship"
        return {
            "orders": [
                {"order_id": existing_order, "item_id": "9876543210", "status": status, "status_text": "待发货", "created_at": "2026-08-15 12:10:00"},
                {"order_id": missing_order, "item_id": "9876543210", "status": status, "status_text": "待发货", "created_at": "2026-08-15 12:20:00"},
                {"order_id": other_item_order, "item_id": "1111111111", "status": status, "status_text": "待发货", "created_at": "2026-08-15 12:30:00"},
            ],
            "truncated": False,
        }

    spec_calls = []

    async def fetch_spec(client, order_id):
        spec_calls.append((client.owner_admin_id, order_id))
        return {"spec_name": "票类", "spec_value": "普"}

    monkeypatch.setattr(xianyu, "_repository_for", lambda _user: Repository(str(tmp_path / "xianyu.db"), secret=b"x" * 32))
    monkeypatch.setattr(xianyu, "_client_from_cookie_records", lambda records: Client(records[0]["owner_admin_id"]))
    monkeypatch.setattr(xianyu, "_fetch_merchant_orders", fetch)
    monkeypatch.setattr(xianyu, "_fetch_order_spec", fetch_spec)
    monkeypatch.setattr(xianyu, "_cookie_records", lambda _client: [{"name": "cookie2", "value": "session"}])
    monkeypatch.setattr(xianyu, "load_accounts", lambda: {
        "bili_94173063514": SimpleNamespace(username="当前真实账号名"),
    })
    monkeypatch.setattr(xianyu, "_cpp_application_tasks", lambda _user: ([], {}))
    monkeypatch.setattr(xianyu, "admin_public_tasks", lambda request, limit: {
        "tasks": [
            {
                "id": "current-selected",
                "owner_admin_id": 7,
                "status": "pending_review",
                "xianyu_order_id": existing_order,
                "project_id": 100536,
                "deadline": 1786791600,
            },
            {
                "id": "same-order-other-batch",
                "owner_admin_id": 7,
                "status": "success",
                "xianyu_order_id": missing_order,
                "project_id": 100536,
                "deadline": 1786186800,
            },
            {
                "id": "wrong-order-current-batch",
                "owner_admin_id": 7,
                "status": "pending_review",
                "xianyu_order_id": unmatched_application_order,
                "account_id": "bili_94173063514",
                "account_label": "bili_94173063514",
                "username": "提交时账号名",
                "created_at": 1786752000,
                "project_id": 100536,
                "deadline": 1786791600,
            },
        ],
    })

    result = asyncio.run(xianyu.xianyu_missing_application_orders({
        "item_id": "9876543210",
        "status": "pending_ship",
        "owner_admin_id": 7,
        "campaign_key": "100536",
        "sale_window_ms": 1786791600000,
    }, _request()))

    assert loaded_owners == [7]
    assert spec_calls == [(7, missing_order)]
    assert result["matched_count"] == 2
    assert result["existing_count"] == 1
    assert result["missing_count"] == 1
    assert result["missing_orders"] == [{
        "order_id": missing_order,
        "item_id": "9876543210",
        "status": "pending_ship",
        "status_text": "待发货",
        "created_at": "2026-08-15 12:20:00",
        "spec_name": "票类",
        "spec_value": "普",
        "owner_admin_id": 7,
    }]
    assert result["spec_options"] == [{
        "name": "票类",
        "value": "普",
        "label": "票类 / 普",
    }]
    assert result["unmatched_application_count"] == 1
    assert result["unmatched_applications"] == [{
        "task_id": "wrong-order-current-batch",
        "order_id": unmatched_application_order,
        "owner_admin_id": 7,
        "account_label": "当前真实账号名",
        "business": "bilibili",
        "created_at": 1786752000,
        "status": "pending_review",
    }]


def test_missing_application_query_accepts_multiple_campaign_sale_windows(tmp_path, monkeypatch):
    first_order = "3316528560039024990"
    second_order = "3316528560039024991"

    class Client:
        cookies = httpx.Cookies()

        async def aclose(self):
            return None

    class Repository(xianyu.XianyuRepository):
        def statuses(self, _owner_ids):
            return [{"owner_admin_id": 7, "connected": True, "account_name": "代理七闲鱼"}]

        def load_cookies(self, _owner_admin_id):
            return [{"name": "cookie2", "value": "session"}]

        def save_session(self, *_args, **_kwargs):
            return None

    async def fetch(_client, status, **_kwargs):
        return {
            "orders": [
                {"order_id": first_order, "item_id": "9876543210", "status": status, "status_text": "待发货", "created_at": "2026-08-15 12:10:00"},
                {"order_id": second_order, "item_id": "9876543210", "status": status, "status_text": "待发货", "created_at": "2026-08-15 12:20:00"},
            ],
            "truncated": False,
        }

    monkeypatch.setattr(xianyu, "_repository_for", lambda _user: Repository(str(tmp_path / "xianyu.db"), secret=b"x" * 32))
    monkeypatch.setattr(xianyu, "_client_from_cookie_records", lambda _records: Client())
    monkeypatch.setattr(xianyu, "_fetch_merchant_orders", fetch)
    monkeypatch.setattr(xianyu, "_fetch_order_spec", lambda *_args: asyncio.sleep(0, result={}))
    monkeypatch.setattr(xianyu, "_cookie_records", lambda _client: [{"name": "cookie2", "value": "session"}])
    monkeypatch.setattr(xianyu, "load_accounts", lambda: {})
    monkeypatch.setattr(xianyu, "admin_public_tasks", lambda request, limit: {"tasks": [
        {
            "id": "first-selected-window",
            "owner_admin_id": 7,
            "xianyu_order_id": first_order,
            "project_id": 100536,
            "deadline": 1786791600,
        },
    ]})
    monkeypatch.setattr(xianyu, "_cpp_application_tasks", lambda _user: ([
        {
            "id": "second-selected-window",
            "owner_admin_id": 7,
            "xianyu_order_id": second_order,
            "event_id": "100537",
            "sale_time": "2026-08-18 19:00:00",
        },
    ], {}))

    result = asyncio.run(xianyu.xianyu_missing_application_orders({
        "item_id": "9876543210",
        "status": "pending_ship",
        "owner_admin_id": 7,
        "campaign_scopes": [
            {"business": "bilibili", "campaign_key": "100536", "sale_window_ms": 1786791600000},
            {"business": "cpp", "campaign_key": "100537", "sale_window_ms": 1787050800000},
        ],
    }, _request()))

    assert result["matched_count"] == 2
    assert result["existing_count"] == 2
    assert result["missing_count"] == 0
    assert result["unmatched_application_count"] == 0


def test_missing_application_query_selects_cpp_activity_from_bilibili_entry(tmp_path, monkeypatch):
    cpp_order_id = "3316528560039024990"

    class Client:
        cookies = httpx.Cookies()

        async def aclose(self):
            return None

    class Repository(xianyu.XianyuRepository):
        def statuses(self, _owner_ids):
            return [{"owner_admin_id": 7, "connected": True, "account_name": "代理七闲鱼"}]

        def load_cookies(self, _owner_admin_id):
            return [{"name": "cookie2", "value": "session"}]

        def save_session(self, *_args, **_kwargs):
            return None

    async def fetch(_client, status, **_kwargs):
        return {
            "orders": [{
                "order_id": cpp_order_id,
                "item_id": "9876543210",
                "status": status,
                "status_text": "待发货",
                "created_at": "2026-08-15 12:20:00",
            }],
            "truncated": False,
        }

    monkeypatch.setattr(xianyu, "_repository_for", lambda _user: Repository(str(tmp_path / "xianyu.db"), secret=b"x" * 32))
    monkeypatch.setattr(xianyu, "_client_from_cookie_records", lambda _records: Client())
    monkeypatch.setattr(xianyu, "_fetch_merchant_orders", fetch)
    monkeypatch.setattr(xianyu, "_fetch_order_spec", lambda *_args: asyncio.sleep(0, result={}))
    monkeypatch.setattr(xianyu, "_cookie_records", lambda _client: [{"name": "cookie2", "value": "session"}])
    monkeypatch.setattr(xianyu, "load_accounts", lambda: {})
    monkeypatch.setattr(xianyu, "admin_public_tasks", lambda request, limit: {"tasks": []})
    monkeypatch.setattr(xianyu, "_cpp_application_tasks", lambda _user: ([{
        "task_id": "cpp-task-shared-order",
        "owner_admin_id": 7,
        "status": "pending_review",
        "xianyu_order_id": cpp_order_id,
        "event_id": "cpp-activity-is-independent",
        "sale_time": "2026-08-19 19:00:00",
    }], {}))

    result = asyncio.run(xianyu.xianyu_missing_application_orders({
        "business": "bilibili",
        "item_id": "9876543210",
        "status": "pending_ship",
        "owner_admin_id": 7,
        "campaign_scopes": [{
            "business": "cpp",
            "campaign_key": "cpp-activity-is-independent",
            "sale_window_ms": "2026-08-19 19:00:00",
        }],
    }, _request()))

    assert result["matched_count"] == 1
    assert result["existing_count"] == 1
    assert result["missing_count"] == 0
    assert result["unmatched_application_count"] == 0
    assert result["unmatched_applications"] == []


def test_missing_application_query_supports_multiple_spec_filters(tmp_path, monkeypatch):
    class Client:
        def __init__(self):
            self.cookies = httpx.Cookies()

        async def aclose(self):
            return None

    class Repository(xianyu.XianyuRepository):
        def statuses(self, _owner_ids):
            return [{"owner_admin_id": 7, "connected": True, "account_name": "代理七闲鱼"}]

        def load_cookies(self, _owner_admin_id):
            return [{"name": "cookie2", "value": "session"}]

        def save_session(self, *_args, **_kwargs):
            return None

    async def fetch(_client, status, **_kwargs):
        return {
            "orders": [
                {
                    "order_id": "3316528560039024990",
                    "item_id": "9876543210",
                    "status": status,
                    "status_text": "待发货",
                    "created_at": "2026-08-15 12:30:00",
                    "spec_name": "票类",
                    "spec_value": "普通票",
                },
                {
                    "order_id": "3316528560039024991",
                    "item_id": "9876543210",
                    "status": status,
                    "status_text": "待发货",
                    "created_at": "2026-08-15 12:20:00",
                    "spec_name": "票类",
                    "spec_value": "VIP票",
                },
                {
                    "order_id": "3316528560039024992",
                    "item_id": "9876543210",
                    "status": status,
                    "status_text": "待发货",
                    "created_at": "2026-08-15 12:10:00",
                    "spec_name": "区域",
                    "spec_value": "A区",
                },
                {
                    "order_id": "3316528560039024993",
                    "item_id": "9876543210",
                    "status": status,
                    "status_text": "待发货",
                    "created_at": "2026-08-15 12:00:00",
                    "spec_name": "",
                    "spec_value": "",
                },
            ],
            "truncated": False,
        }

    monkeypatch.setattr(xianyu, "_repository_for", lambda _user: Repository(str(tmp_path / "xianyu.db"), secret=b"x" * 32))
    monkeypatch.setattr(xianyu, "_client_from_cookie_records", lambda _records: Client())
    monkeypatch.setattr(xianyu, "_fetch_merchant_orders", fetch)
    monkeypatch.setattr(xianyu, "_fetch_order_spec", lambda *_args: asyncio.sleep(0, result={
        "spec_name": "",
        "spec_value": "",
    }))
    monkeypatch.setattr(xianyu, "_cookie_records", lambda _client: [{"name": "cookie2", "value": "session"}])
    monkeypatch.setattr(xianyu, "load_accounts", lambda: {})
    monkeypatch.setattr(xianyu, "admin_public_tasks", lambda request, limit: {"tasks": []})

    result = asyncio.run(xianyu.xianyu_missing_application_orders({
        "item_id": "9876543210",
        "status": "pending_ship",
        "owner_admin_id": 7,
        "specs": [
            {"name": "票类", "value": "普通票"},
            {"name": "区域", "value": "A区"},
        ],
    }, _request()))

    assert result["matched_count"] == 2
    assert result["missing_count"] == 2
    assert [order["order_id"] for order in result["missing_orders"]] == [
        "3316528560039024990",
        "3316528560039024992",
    ]
    assert result["spec_options"] == [
        {"name": "", "value": "", "label": "—", "unspecified": True},
        {"name": "区域", "value": "A区", "label": "区域 / A区"},
        {"name": "票类", "value": "VIP票", "label": "票类 / VIP票"},
        {"name": "票类", "value": "普通票", "label": "票类 / 普通票"},
    ]


def test_missing_application_query_rejects_owner_outside_agent_scope():
    with pytest.raises(HTTPException) as exc:
        asyncio.run(xianyu.xianyu_missing_application_orders({
            "item_id": "9876543210",
            "owner_admin_id": 8,
        }, _request(role="admin", user_id=7)))

    assert exc.value.status_code == 404


def test_super_admin_queries_each_order_with_its_owner_session(monkeypatch):
    order_7 = "3316528560039024990"
    order_8 = "3316528560039024991"
    loaded = []
    saved = []

    class Client:
        def __init__(self, owner_admin_id):
            self.owner_admin_id = owner_admin_id
            self.cookies = httpx.Cookies()

        async def aclose(self):
            return None

    class Repository:
        def cached_prices(self, _order_ids):
            return {}

        def load_cookies(self, owner_admin_id):
            loaded.append(owner_admin_id)
            return [{"owner_admin_id": owner_admin_id}]

        def save_price(self, value):
            return value

        def save_session(self, _name, _account_id, _cookies, owner_admin_id, **_kwargs):
            saved.append(owner_admin_id)

        def status(self, owner_admin_id):
            return {"connected": owner_admin_id == 1, "account_name": "超管闲鱼"}

    async def verify(client):
        return {
            "account_name": f"管理员{client.owner_admin_id}闲鱼",
            "account_id": str(client.owner_admin_id),
        }

    async def fetch(client, order_id):
        expected_owner = 7 if order_id == order_7 else 8
        assert client.owner_admin_id == expected_owner
        return {"order_id": order_id, "amount_cents": expected_owner * 100}

    monkeypatch.setattr(xianyu, "_visible_success_xianyu_owners", lambda _user: {
        order_7: 7,
        order_8: 8,
    })
    monkeypatch.setattr(xianyu, "_repository", lambda: Repository())
    monkeypatch.setattr(
        xianyu,
        "_client_from_cookie_records",
        lambda records: Client(records[0]["owner_admin_id"]),
    )
    monkeypatch.setattr(xianyu, "_verify_account", verify)
    monkeypatch.setattr(xianyu, "_fetch_order_price", fetch)

    result = asyncio.run(xianyu.xianyu_order_prices(
        {"order_ids": [order_7, order_8]},
        _request(role="super_admin", user_id=1),
    ))

    assert loaded == [7, 8]
    assert saved == [7, 8]
    assert [item["amount_cents"] for item in result["orders"]] == [700, 800]


def test_qr_generate_uses_api_scan_flow_without_cookie_input(monkeypatch):
    class Client:
        async def aclose(self):
            return None

    pending = xianyu._PendingQr(
        client=Client(),
        login_data={"t": "1", "ck": "2"},
        created_at=xianyu.time.time(),
    )

    async def launch_api_qr():
        return pending, "data:image/png;base64,api-qr"

    monkeypatch.setattr(xianyu, "_launch_api_qr", launch_api_qr)

    result = asyncio.run(xianyu.xianyu_qr_generate(_request()))
    try:
        assert result["status"] == "new"
        assert result["qr_data_url"].startswith("data:image/png;base64,")
        assert result["session_id"] in xianyu._pending_qr
    finally:
        asyncio.run(xianyu._remove_pending(result["session_id"]))


@pytest.mark.parametrize("agent_level", [1, 2])
def test_agents_can_generate_qr_for_their_own_xianyu_login(monkeypatch, agent_level):
    owner_admin_id = 10 + agent_level

    class Client:
        async def aclose(self):
            return None

    async def launch_api_qr():
        return xianyu._PendingQr(
            client=Client(),
            login_data={"t": "1", "ck": "2"},
            created_at=xianyu.time.time(),
        ), "data:image/png;base64,admin-qr"

    monkeypatch.setattr(xianyu, "_launch_api_qr", launch_api_qr)
    result = asyncio.run(xianyu.xianyu_qr_generate(
        _request(role="admin", user_id=owner_admin_id, agent_level=agent_level),
    ))
    try:
        assert result["status"] == "new"
        assert xianyu._pending_qr[result["session_id"]].owner_admin_id == owner_admin_id
    finally:
        asyncio.run(xianyu._remove_pending(result["session_id"]))


def test_visible_xianyu_session_summaries_are_scoped_without_cookies(tmp_path, monkeypatch):
    repository = xianyu.XianyuRepository(
        db_path=str(tmp_path / "xianyu.db"),
        secret_path=str(tmp_path / "xianyu.key"),
    )
    repository.save_session("本人闲鱼", "self", [{"name": "cookie2", "value": "secret"}], 7)
    repository.save_session("下级闲鱼", "child", [{"name": "cookie2", "value": "secret"}], 8)
    repository.save_session("不可见闲鱼", "hidden", [{"name": "cookie2", "value": "secret"}], 9)
    monkeypatch.setattr(xianyu, "_repository_instance", repository)

    request = _request(role="admin", user_id=7)
    request.state.admin_user["visible_owner_ids"] = [7, 8]
    result = xianyu.xianyu_sessions_status(request)

    assert {item["owner_admin_id"] for item in result} == {7, 8}
    assert all("cookies" not in item for item in result)


@pytest.mark.parametrize("agent_level", [1, 2])
def test_agents_only_remove_their_own_xianyu_session(monkeypatch, agent_level):
    owner_admin_id = 20 + agent_level
    cleared = []

    class Repository:
        def clear_session(self, target_owner_admin_id):
            cleared.append(target_owner_admin_id)

    monkeypatch.setattr(xianyu, "_repository_instance", Repository())
    result = xianyu.xianyu_session_delete(
        _request(role="admin", user_id=owner_admin_id, agent_level=agent_level),
    )

    assert result == {"status": "deleted"}
    assert cleared == [owner_admin_id]


def test_agent_cannot_poll_another_agents_xianyu_qr():
    class Client:
        async def aclose(self):
            return None

    session_id = "another-agents-pending-qr"
    xianyu._pending_qr[session_id] = xianyu._PendingQr(
        client=Client(),
        login_data={"t": "1", "ck": "2"},
        created_at=xianyu.time.time(),
        owner_admin_id=99,
    )
    try:
        with pytest.raises(HTTPException) as hidden:
            asyncio.run(xianyu.xianyu_qr_poll(
                {"session_id": session_id},
                _request(role="admin", user_id=7, agent_level=2),
            ))
        assert hidden.value.status_code == 404
    finally:
        asyncio.run(xianyu._remove_pending(session_id))


def test_confirmed_qr_keeps_login_when_account_metadata_is_temporarily_unavailable(
    monkeypatch,
):
    class Client:
        def __init__(self):
            self.cookies = httpx.Cookies()
            self.cookies.set("_m_h5_tk", "token_1", domain=".goofish.com")
            self.cookies.set("unb", "10001", domain=".goofish.com")
            self.cookies.set("cookie2", "session", domain=".goofish.com")

        async def aclose(self):
            return None

    class Repository:
        def save_session(self, account_name, account_id, cookies, owner_admin_id, *, verified):
            assert owner_admin_id == 1
            assert account_name == "已扫码闲鱼账号"
            assert account_id == ""
            assert verified is False
            assert {item["name"] for item in cookies} >= {
                "_m_h5_tk", "unb", "cookie2",
            }
            return {
                "connected": False,
                "has_session": True,
                "verification_state": "pending",
                "account_name": account_name,
                "account_id": account_id,
            }

    async def account_temporarily_unavailable(_client):
        raise xianyu.XianyuSessionExpired("扫码已确认，但未读取到闲鱼账号")

    session_id = "confirmed-without-account-metadata"
    xianyu._pending_qr[session_id] = xianyu._PendingQr(
        client=Client(),
        login_data={"t": "1", "ck": "2"},
        created_at=xianyu.time.time(),
        status="confirmed",
        owner_admin_id=1,
    )
    monkeypatch.setattr(xianyu, "_verify_account", account_temporarily_unavailable)
    monkeypatch.setattr(xianyu, "_repository", lambda: Repository())

    result = asyncio.run(xianyu.xianyu_qr_poll(
        {"session_id": session_id},
        _request(role="admin", user_id=1, agent_level=2),
    ))

    assert result["status"] == "confirmed"
    assert result["session"]["connected"] is False
    assert result["session"]["verification_state"] == "pending"
    assert session_id not in xianyu._pending_qr


def test_confirmed_qr_switches_to_second_identity_verification_qr(monkeypatch):
    class Client:
        def __init__(self):
            self.cookies = httpx.Cookies()

        async def post(self, *_args, **_kwargs):
            return httpx.Response(200, json={
                "content": {"data": {
                    "qrCodeStatus": "CONFIRMED",
                    "iframeRedirect": True,
                    "iframeRedirectUrl": "https://passport.goofish.com/iv/mini/normal_validate.htm",
                }},
            })

        async def aclose(self):
            return None

    async def prepare(pending, iframe_url):
        assert iframe_url.endswith("normal_validate.htm")
        pending.status = "verification_required"
        pending.face_htoken = "token"
        pending.face_qr_data_url = "data:image/png;base64,face-qr"

    session_id = "needs-identity-verification"
    xianyu._pending_qr[session_id] = xianyu._PendingQr(
        client=Client(),
        login_data={"t": "1", "ck": "2"},
        created_at=xianyu.time.time(),
        owner_admin_id=1,
    )
    monkeypatch.setattr(xianyu, "_prepare_face_verification", prepare)

    result = asyncio.run(xianyu.xianyu_qr_poll(
        {"session_id": session_id},
        _request(),
    ))
    try:
        assert result["status"] == "verification_required"
        assert result["qr_data_url"] == "data:image/png;base64,face-qr"
        assert "继续" in result["message"]
    finally:
        asyncio.run(xianyu._remove_pending(session_id))


def test_face_verification_html_is_parsed_and_untrusted_urls_are_rejected():
    class Client:
        def __init__(self):
            self.cookies = httpx.Cookies()
            self.responses = [
                httpx.Response(200, text='htoken=abc_123; window.location.href="https://passport.goofish.com/iv/mini/verify_modes.htm?htoken=abc_123&amp;_umidfg="'),
                httpx.Response(200, text='new Qrcode({ text: "https://passport.goofish.com/iv/face?id=1"'),
            ]

        async def get(self, *_args, **_kwargs):
            return self.responses.pop(0)

        async def aclose(self):
            return None

    pending = xianyu._PendingQr(Client(), {}, xianyu.time.time())
    asyncio.run(xianyu._prepare_face_verification(
        pending,
        "https://passport.goofish.com/iv/mini/normal_validate.htm",
    ))
    assert pending.status == "verification_required"
    assert pending.face_htoken == "abc_123"
    assert pending.face_qr_data_url.startswith("data:image/png;base64,")

    with pytest.raises(xianyu.XianyuUpstreamError):
        xianyu._trusted_login_url("https://example.com/steal")


def test_face_verification_success_follows_login_url_and_collects_unb():
    class Client:
        def __init__(self):
            self.cookies = httpx.Cookies()
            self.visited = []

        async def get(self, url, **_kwargs):
            self.visited.append(url)
            if url == xianyu._FACE_CHECK_URL:
                return httpx.Response(200, json={
                    "content": {
                        "code": "3",
                        "url": "https://passport.goofish.com/iv/mini/ivCheckLogin.htm?htoken=abc",
                    },
                })
            self.cookies.set("unb", "10001", domain=".goofish.com")
            self.cookies.set("cookie2", "session", domain=".goofish.com")
            return httpx.Response(200)

        async def aclose(self):
            return None

    pending = xianyu._PendingQr(
        Client(),
        {},
        xianyu.time.time(),
        status="verification_required",
        face_htoken="abc",
        face_qr_data_url="data:image/png;base64,face-qr",
    )
    result = asyncio.run(xianyu._poll_face_verification(pending))
    assert result["status"] == "confirmed"
    assert pending.status == "confirmed"
    assert xianyu._cookie_value(pending.client, "unb") == "10001"


def test_reconciliation_product_catalog_uses_visible_sellers_and_returns_only_products(monkeypatch):
    from contextlib import asynccontextmanager
    from src.platform import xianyu_broadcast as broadcast, xianyu_order_preview as preview

    repository = SimpleNamespace(statuses=lambda ids: [
        {"owner_admin_id": 7, "connected": True}, {"owner_admin_id": 8, "connected": True},
        {"owner_admin_id": 9, "connected": True}, {"owner_admin_id": 10, "connected": False},
    ])
    monkeypatch.setattr(xianyu, "_repository_for", lambda user: repository)
    monkeypatch.setattr(xianyu, "_visible_owner_ids_for", lambda user: {7, 8, 10})
    monkeypatch.setattr(xianyu, "_can_access_owner", lambda user, owner: owner in {7, 8, 10})
    calls = []

    @asynccontextmanager
    async def session(repo, owner):
        assert repo is repository
        yield owner, "seller", object()

    async def orders(client, cache, **kwargs):
        calls.append(client)
        if client == 7:
            return [
                {"item_id": "1234567890", "title": "测试商品甲", "status": "shipped", "buyer": "private"},
                {"item_id": "1234567890", "title": "测试商品甲", "status": "completed"},
            ], False
        return [{"item_id": "9876543210", "title": "测试商品乙", "status": "pending_ship"}], False

    monkeypatch.setattr(broadcast, "_seller_session", session)
    monkeypatch.setattr(preview, "preview_orders", orders)
    request = _request(role="super_admin", user_id=7)
    result = asyncio.run(xianyu.xianyu_reconciliation_products(request))
    assert calls == [7, 8]
    assert result == {"items": [
        {"item_id": "1234567890", "title": "测试商品甲"},
        {"item_id": "9876543210", "title": "测试商品乙"},
    ], "errors": []}
    calls.clear()
    selected = asyncio.run(xianyu.xianyu_reconciliation_products(request, "8"))
    assert calls == [8] and selected["items"] == result["items"][1:]
    with pytest.raises(HTTPException) as unauthorized:
        asyncio.run(xianyu.xianyu_reconciliation_products(request, "9"))
    assert unauthorized.value.status_code == 404
