import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src.platform import xianyu as xy
from src.platform import xianyu_revenue_checks as checks


ORDER = "5127917652405007232"
OTHER = "5127474279207091408"


def attempt(ticket, *, order=ORDER, owner=7, project=1008877, count=1, **fields):
    return {
        "job_id": f"job-{ticket}", "order_id": ticket, "xianyu_order_id": order,
        "owner_admin_id": owner, "project_id": project, "ticket_count": count, **fields,
    }


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    repository = xy.XianyuRepository(str(tmp_path / "market.db"), secret=b"x" * 32)
    rows = []
    monkeypatch.setattr(checks, "_success_rows", lambda *_args: rows)
    monkeypatch.setattr(xy, "_repository_for", lambda _user: repository)
    user = {"id": 7, "role": "super_admin"}
    request = SimpleNamespace(state=SimpleNamespace(admin_user=user))
    return SimpleNamespace(repository=repository, rows=rows, user=user, request=request)


def save_quantity(repository, order, quantity, owner=7):
    repository.save_price({
        "order_id": order, "amount_cents": 8000, "verification_owner_id": owner,
        "order_verified": True, "purchase_quantity": quantity,
    })


def test_history_quantity_ignores_cancelled_status_and_deduplicates_ticket_ids(scenario):
    save_quantity(scenario.repository, ORDER, 1)
    scenario.rows.extend([
        attempt("ticket-1", ticket_status="refunded", count=4, buyers_secured=["a", "a"]),
        attempt("ticket-1", ticket_status="refunded", count=4, buyers_secured=["a"]),
        attempt("ticket-2", ticket_status="cancelled", deadline=2, account_id="other"),
    ])
    check = checks.revenue_checks(scenario.request)["checks"][0]
    assert check["secured_quantity"] == 2
    assert check["purchase_quantity"] == 1
    assert check["status"] == "abnormal"
    assert check["reasons"] == ["多抢 1 张"]
    save_quantity(scenario.repository, ORDER, 2)
    assert checks.revenue_checks(scenario.request)["checks"][0]["status"] == "normal"


def test_manual_review_persists_across_refresh_and_resets_when_new_tickets_arrive(scenario):
    save_quantity(scenario.repository, ORDER, 1)
    scenario.rows.extend([attempt("ticket-1"), attempt("ticket-2")])
    check = checks.revenue_checks(scenario.request)["checks"][0]
    body = {**check, "business": "bilibili", "normal": True}
    response = checks.review_revenue_order(body, scenario.request)
    assert response["check"]["status"] == "normal"
    assert checks.revenue_checks(scenario.request)["checks"][0]["reviewed"]
    checks.review_revenue_order({**body, "normal": False}, scenario.request)
    assert checks.revenue_checks(scenario.request)["checks"][0]["status"] == "abnormal"
    checks.review_revenue_order(body, scenario.request)
    scenario.rows.append(attempt("ticket-3"))
    assert checks.revenue_checks(scenario.request)["checks"][0]["status"] == "abnormal"
    with pytest.raises(HTTPException) as exc:
        checks.review_revenue_order(body, scenario.request)
    assert exc.value.status_code == 409


def test_number_format_duplicate_use_and_unverified_orders(scenario):
    scenario.rows.extend([
        attempt("ticket-1", order="https://test.invalid"),
        attempt("ticket-2", order=OTHER),
        attempt("ticket-3", order=OTHER, owner=8),
        attempt("ticket-4"),
    ])
    scenario.repository.save_query_error(ORDER, "平台繁忙", owner_admin_id=7)
    found = checks.revenue_checks(scenario.request)["checks"]
    assert [item["status"] for item in found] == ["abnormal", "abnormal", "abnormal", "pending"]
    scenario.repository.save_revenue_order_issue(7, ORDER, "闲鱼订单不存在")
    found = checks.revenue_checks(scenario.request)["checks"]
    assert found[-1]["status"] == "abnormal"
    scenario.user["role"] = "admin"
    with pytest.raises(HTTPException) as exc:
        checks.review_revenue_order({**found[2], "normal": True}, scenario.request)
    assert exc.value.status_code == 403


def test_supplemental_purchase_is_counted_once(scenario):
    save_quantity(scenario.repository, ORDER, 1)
    scenario.rows.extend([attempt("ticket-1", count=2), attempt("ticket-2")])
    with scenario.repository._connect() as db:
        db.execute("INSERT INTO xianyu_application_order_links VALUES (?,?,?,?,?,?,?,?,?)",
                   (OTHER, ORDER, 7, "bilibili", "job-ticket-1", 2, 1, 1, 7))
    check = checks.revenue_checks(scenario.request)["checks"][0]
    assert check["purchase_quantity"] == 3
    assert check["secured_quantity"] == 3
    assert check["status"] == "normal"


def test_explicit_product_campaign_mismatch(scenario):
    scenario.repository.save_price({
        "order_id": ORDER, "amount_cents": 8000, "verification_owner_id": 7,
        "order_verified": True, "purchase_quantity": 1, "item_title": "COMICUP 32 普票",
    })
    scenario.rows.append(attempt("ticket-1", project_name="上海 · CP33"))
    check = checks.revenue_checks(scenario.request)["checks"][0]
    assert check["status"] == "abnormal"
    assert check["reasons"] == ["闲鱼商品标注的 CP 届数与活动不符"]


def test_detail_quantity_requires_matching_seller_and_order(monkeypatch):
    payload = {
        "data": {"orderId": ORDER, "seller": True,
                 "itemInfo": {"buyAmount": "2", "title": "测试商品", "price": "80.00"}}
    }

    async def fetch(*_args):
        return payload

    monkeypatch.setattr(xy, "_mtop_request", fetch)
    price = asyncio.run(xy._fetch_order_price(None, ORDER))
    assert price["purchase_quantity"] == 2
    assert price["order_verified"] is True
    payload["data"]["seller"] = False
    with pytest.raises(xy.XianyuOrderMismatch):
        asyncio.run(xy._fetch_order_price(None, ORDER))
